#!/usr/bin/env python3
"""Validate a test-workflow report, optionally against its lifecycle state."""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from cases import case_pass_errors, special_plan_errors
from state import pending_actions


START = "TEST_WORKFLOW_RESULT_V2"
END = "END_TEST_WORKFLOW_RESULT"
FIELDS = [
    "TEST_WORKFLOW_ID",
    "STATUS",
    "BUSINESS_STATUS",
    "MODULE",
    "SCOPE",
    "CODE_REVISION",
    "START_TIME",
    "END_TIME",
    "TOTAL",
    "PASSED",
    "FAILED",
    "SKIPPED",
    "SUMMARY",
]
STATUSES = {"PASS", "FAIL", "BLOCKED", "ERROR", "TIMEOUT"}
BUSINESS_STATUSES = {"PASS", "FAIL", "NOT_RUN", "UNKNOWN"}
SCOPE_PATTERN = re.compile(r"^(default|acceptance|scenario:[A-Za-z0-9_.-]+|custom:[^\r\n]+)$")


def parse_header(path):
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != START:
        raise ValueError("report must start with {}".format(START))
    values = {}
    order = []
    for line in lines[1:]:
        if line.strip() == END:
            break
        if ":" not in line:
            raise ValueError("invalid header line: {}".format(line))
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if key in values:
            raise ValueError("duplicate field: {}".format(key))
        values[key] = value
        order.append(key)
    else:
        raise ValueError("missing {}".format(END))
    if order != FIELDS:
        raise ValueError("header fields/order mismatch: {}".format(order))
    return values


def parse_time(value, field, errors):
    try:
        if hasattr(datetime, "fromisoformat"):
            parsed = datetime.fromisoformat(value)
        else:
            # Python 3.6 strptime requires numeric offsets without a colon.
            match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(\.\d{1,6})?(Z|[+-]\d{2}:?\d{2})?", value)
            if not match:
                raise ValueError("invalid timestamp")
            day, clock, fraction, offset = match.groups()
            fmt = "%Y-%m-%dT%H:%M:%S"
            timestamp = day + "T" + clock
            if fraction:
                fmt += ".%f"
                timestamp += fraction
            if offset:
                fmt += "%z"
                timestamp += "+0000" if offset == "Z" else offset.replace(":", "")
            parsed = datetime.strptime(timestamp, fmt)
        if parsed.tzinfo is None:
            errors.append("{} must include a timezone".format(field))
            return None
        return parsed
    except ValueError:
        errors.append("{} is not ISO-8601".format(field))
        return None


def validate(path, values, state=None, run_dir=None):
    path = Path(path).resolve()
    errors = []
    workflow_id = values["TEST_WORKFLOW_ID"]
    module = values["MODULE"]
    status = values["STATUS"]
    business_status = values["BUSINESS_STATUS"]

    if not re.fullmatch(r"[A-Za-z0-9_.-]+_\d{8}_\d{6}(?:_\d{2,})?", workflow_id):
        errors.append("invalid TEST_WORKFLOW_ID format")
    if not workflow_id.startswith(module + "_"):
        errors.append("TEST_WORKFLOW_ID must start with MODULE prefix")
    if path.name != workflow_id + ".md" or path.parent.name != "reports":
        errors.append("report path must be .workflow/reports/<TEST_WORKFLOW_ID>.md")
    if status not in STATUSES:
        errors.append("invalid STATUS")
    if business_status not in BUSINESS_STATUSES:
        errors.append("invalid BUSINESS_STATUS")
    if status == "PASS" and business_status != "PASS":
        errors.append("overall PASS requires BUSINESS_STATUS PASS")
    if status == "FAIL" and business_status != "FAIL":
        errors.append("overall FAIL requires BUSINESS_STATUS FAIL")
    if not SCOPE_PATTERN.match(values["SCOPE"]):
        errors.append("invalid SCOPE")
    if not values["CODE_REVISION"]:
        errors.append("CODE_REVISION is empty")

    start_time = parse_time(values["START_TIME"], "START_TIME", errors)
    end_time = parse_time(values["END_TIME"], "END_TIME", errors)
    if start_time is not None and end_time is not None and end_time < start_time:
        errors.append("END_TIME must not be earlier than START_TIME")

    counts = {}
    for field in ("TOTAL", "PASSED", "FAILED", "SKIPPED"):
        value = values[field]
        if value == "UNKNOWN":
            counts[field] = None
        elif value.isdigit():
            counts[field] = int(value)
        else:
            counts[field] = "INVALID"
            errors.append("{} must be a non-negative integer or UNKNOWN".format(field))
    known = [value is not None and value != "INVALID" for value in counts.values()]
    unknown = [value is None for value in counts.values()]
    if any(known) and any(unknown):
        errors.append("result counts must be all numeric or all UNKNOWN")
    if all(known):
        if counts["TOTAL"] != counts["PASSED"] + counts["FAILED"] + counts["SKIPPED"]:
            errors.append("TOTAL must equal PASSED + FAILED + SKIPPED")
        if business_status == "PASS":
            if counts["FAILED"] != 0:
                errors.append("BUSINESS_STATUS PASS requires FAILED == 0")
            if counts["TOTAL"] <= 0 or counts["PASSED"] <= 0:
                errors.append("numeric BUSINESS_STATUS PASS requires at least one passed scenario")
        if business_status == "FAIL" and counts["FAILED"] <= 0:
            errors.append("numeric BUSINESS_STATUS FAIL requires FAILED > 0")
    if not values["SUMMARY"] or "\n" in values["SUMMARY"]:
        errors.append("SUMMARY must be one non-empty line")

    if state is not None:
        if state.get("schema_version") != 2:
            errors.append("state schema must be version 2")
        if state.get("test_workflow_id") != workflow_id:
            errors.append("report TEST_WORKFLOW_ID does not match state")
        if state.get("module") != module:
            errors.append("report MODULE does not match state")
        if state.get("scope") != values["SCOPE"]:
            errors.append("report SCOPE does not match state")
        expected_status = state.get("status") if state.get("phase") == "COMPLETED" else state.get("result_candidate")
        if expected_status != status:
            errors.append("report STATUS does not match state result")
        if state.get("business_status") != business_status:
            errors.append("report BUSINESS_STATUS does not match state")
        if business_status == "PASS" and pending_actions(state):
            errors.append("BUSINESS_STATUS PASS requires no unresolved pending action")
        if business_status == "PASS" and (state.get("case_plans") or state.get("special")):
            if run_dir is None:
                errors.append("case plans require a run directory to verify step evidence")
            else:
                errors.extend(case_pass_errors(run_dir, state))
        if state.get("special") and business_status in ("PASS", "FAIL"):
            if business_status == "FAIL" and run_dir is not None:
                errors.extend(special_plan_errors(run_dir, state, require_failure=True))
            if "PLAN.md" not in path.read_text(encoding="utf-8").partition(END)[2]:
                errors.append("special test report must reference PLAN.md")
        if state.get("phase") not in ("REPORTING", "COMPLETED"):
            errors.append("state must be REPORTING or COMPLETED during report validation")
        cleanup_status = state.get("cleanup", {}).get("status")
        if cleanup_status not in ("COMPLETED", "PARTIAL"):
            errors.append("cleanup protocol is not complete")
        if cleanup_status == "PARTIAL" and status != "ERROR":
            errors.append("partial cleanup requires overall STATUS ERROR")
        if status == "PASS" and cleanup_status != "COMPLETED":
            errors.append("overall PASS requires completed cleanup")
        state_report = state.get("report_path")
        if not state_report or Path(state_report).resolve() != path:
            errors.append("report path does not match state.report_path")
        created_at = parse_time(state.get("created_at", ""), "state.created_at", errors)
        if start_time is not None and created_at is not None and start_time != created_at:
            errors.append("START_TIME must equal state.created_at")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report")
    parser.add_argument("--state")
    args = parser.parse_args()
    path = Path(args.report).resolve()
    try:
        values = parse_header(path)
        state = None
        run_dir = None
        if args.state:
            state_path = Path(args.state).resolve()
            run_dir = state_path.parent
            with state_path.open("r", encoding="utf-8") as handle:
                state = json.load(handle)
        errors = validate(path, values, state, run_dir)
    except Exception as error:
        errors = [str(error)]
    result = {"report": str(path), "state": args.state, "valid": not errors, "errors": errors}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
