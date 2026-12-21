"""Parse workflow cases and read their per-step execution evidence."""

import hashlib
import json
import re
from pathlib import Path


IDENTIFIER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


def parse_case(path, module):
    raw = Path(path).read_bytes()
    programs = {item["id"]: item for item in module["programs"]}
    sources = set(programs) | set(module.get("evidence_sources", []))
    case_id = None
    steps = {}
    for number, line in enumerate(raw.decode("utf-8").split("\n"), 1):
        line = line.rstrip("\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            if case_id is None:
                words = line.split()
                if len(words) != 2 or words[0] != "CASE" or not IDENTIFIER.fullmatch(words[1]):
                    raise ValueError("first directive must be CASE <id>")
                case_id = words[1]
                continue
            header, separator, value = line.partition(" | ")
            words = header.split()
            if not separator or len(words) not in (3, 5) or words[0] not in ("SEND", "EXPECT"):
                raise ValueError("expected SEND or EXPECT with a ' | ' separator")
            kind, step_id, target = words[:3]
            if not IDENTIFIER.fullmatch(step_id) or step_id in steps:
                raise ValueError("invalid or duplicate step ID: {}".format(step_id))
            step = {"id": step_id, "kind": kind, "target": target, "line": number}
            if kind == "SEND":
                if len(words) != 3:
                    raise ValueError("SEND does not accept AFTER")
                if target not in programs or programs[target].get("input_mode") == "none":
                    raise ValueError("unknown or noninteractive program: {}".format(target))
                step["input"] = value
            else:
                if target not in sources:
                    raise ValueError("unknown evidence source: {}".format(target))
                if not value.strip():
                    raise ValueError("EXPECT needs an expected result")
                if len(words) == 5:
                    if words[3] != "AFTER" or steps.get(words[4], {}).get("kind") != "SEND":
                        raise ValueError("AFTER must refer to an earlier SEND")
                    step["after"] = words[4]
                step["expected"] = value
            steps[step_id] = step
        except ValueError as error:
            raise ValueError("{}:{}: {}".format(path, number, error))
    if not steps:
        raise ValueError("{}: at least one step is required".format(path))
    return {"id": case_id, "path": str(Path(path).resolve()), "sha256": hashlib.sha256(raw).hexdigest(),
            "steps": list(steps.values()), "checks": {}}


def send_receipt_path(run_dir, case_id, attempt, step_id):
    return run_dir / "case-io" / case_id / str(attempt) / (step_id + ".json")


def read_send_receipt(run_dir, plan, step):
    path = send_receipt_path(run_dir, plan["id"], plan["attempt"], step["id"])
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(receipt, dict) or receipt.get("status") not in ("SENT", "WRITING", "PARTIAL"):
            raise ValueError("invalid receipt")
        if (receipt.get("test_workflow_id") != run_dir.name or receipt.get("case") != plan["id"]
                or receipt.get("attempt") != plan["attempt"] or receipt.get("step") != step["id"]
                or receipt.get("program") != step["target"]
                or receipt.get("input_sha256") != hashlib.sha256(step["input"].encode("utf-8")).hexdigest()):
            raise ValueError("receipt does not match planned SEND")
        return receipt
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"status": "UNKNOWN", "receipt_error": str(path)}


def step_result(run_dir, plan, step):
    if step["kind"] == "EXPECT":
        return plan["checks"].get(step["id"], {})
    receipt = read_send_receipt(run_dir, plan, step)
    if receipt is None:
        return {}
    reconciliation = plan.get("send_reconciliations", {}).get(step["id"])
    if reconciliation and receipt["status"] in ("WRITING", "PARTIAL"):
        return dict(receipt, status="SENT", original_status=receipt["status"],
                    reconciliation=reconciliation)
    return receipt


def case_progress(run_dir, state):
    result = {}
    for case_id, attempts in state.get("case_plans", {}).items():
        plan = attempts[-1]
        result[case_id] = {
            "attempt": plan["attempt"],
            "path": plan["path"],
            "steps": [dict(step, result=step_result(run_dir, plan, step)) for step in plan["steps"]],
        }
    return result


def require_next_step(run_dir, plan, step_id, kind):
    for step in plan["steps"]:
        result = step_result(run_dir, plan, step)
        status = result.get("status")
        if status == ("SENT" if step["kind"] == "SEND" else "PASS"):
            if step["id"] == step_id:
                raise ValueError("case {} step {} is already {}".format(plan["id"], step_id, status))
            continue
        if step["id"] == step_id and step["kind"] == kind and status is None:
            return step
        raise ValueError("case {} is at step {} ({})".format(plan["id"], step["id"], status or "pending"))
    raise ValueError("case {} already completed".format(plan["id"]))


def special_plan_errors(run_dir, state, require_failure=False):
    if not state.get("special"):
        return []
    plan = run_dir / "PLAN.md"
    if not plan.is_file() or not plan.read_text(encoding="utf-8").strip():
        return ["write PLAN.md before starting a special test"]
    if not state.get("case_plans"):
        return ["special tests require plan-cases with a business EXPECT"]
    if require_failure and not any(
            check.get("status") == "FAIL" and check.get("evidence")
            for attempts in state["case_plans"].values() for attempt in attempts
            for check in attempt["checks"].values()):
        return ["special business failure requires a failed EXPECT with evidence"]
    return []


def case_pass_errors(run_dir, state):
    errors = special_plan_errors(run_dir, state)
    for case_id, item in case_progress(run_dir, state).items():
        for step in item["steps"]:
            expected = "SENT" if step["kind"] == "SEND" else "PASS"
            if step["result"].get("status") != expected:
                errors.append("case {} step {} requires {}".format(case_id, step["id"], expected))
    return errors
