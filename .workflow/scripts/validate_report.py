#!/usr/bin/env python3
"""Validate the fixed header of a test-workflow Markdown report."""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path


START = "TEST_WORKFLOW_RESULT_V1"
END = "END_TEST_WORKFLOW_RESULT"
FIELDS = [
    "TEST_WORKFLOW_ID",
    "STATUS",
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


def parse_header(path):
    lines = path.read_text(encoding="utf-8").splitlines()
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


def validate(path, values):
    errors = []
    workflow_id = values["TEST_WORKFLOW_ID"]
    module = values["MODULE"]
    if not re.match(r"^[A-Za-z0-9_.-]+_\d{8}_\d{6}(?:_\d{2})?$", workflow_id):
        errors.append("invalid TEST_WORKFLOW_ID format")
    if not workflow_id.startswith(module + "_"):
        errors.append("TEST_WORKFLOW_ID must start with MODULE prefix")
    if path.stem != workflow_id:
        errors.append("report filename must equal TEST_WORKFLOW_ID.md")
    if values["STATUS"] not in STATUSES:
        errors.append("invalid STATUS")
    if not values["SCOPE"]:
        errors.append("SCOPE is empty")
    if not values["CODE_REVISION"]:
        errors.append("CODE_REVISION is empty")
    for field in ("START_TIME", "END_TIME"):
        try:
            datetime.fromisoformat(values[field])
        except ValueError:
            errors.append("{} is not ISO-8601".format(field))
    counts = {}
    for field in ("TOTAL", "PASSED", "FAILED", "SKIPPED"):
        value = values[field]
        if value == "UNKNOWN":
            counts[field] = None
        elif value.isdigit():
            counts[field] = int(value)
        else:
            errors.append("{} must be a non-negative integer or UNKNOWN".format(field))
    if all(counts.get(field) is not None for field in counts):
        if counts["TOTAL"] != counts["PASSED"] + counts["FAILED"] + counts["SKIPPED"]:
            errors.append("TOTAL must equal PASSED + FAILED + SKIPPED")
    if not values["SUMMARY"] or "\n" in values["SUMMARY"]:
        errors.append("SUMMARY must be one non-empty line")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report")
    args = parser.parse_args()
    path = Path(args.report).resolve()
    try:
        values = parse_header(path)
        errors = validate(path, values)
    except Exception as error:
        errors = [str(error)]
    result = {"report": str(path), "valid": not errors, "errors": errors}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
