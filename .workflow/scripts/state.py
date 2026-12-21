#!/usr/bin/env python3
"""Strict lifecycle/state helper for the Claude-driven test workflow."""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

from cases import (IDENTIFIER, case_pass_errors, case_progress, parse_case,
                   read_send_receipt, require_next_step, special_plan_errors)


PHASES = {
    "CREATED",
    "DISCOVERING",
    "PLANNING",
    "STARTING",
    "WAITING_READY",
    "INTERACTING",
    "VERIFYING",
    "ANALYZING",
    "WAITING_USER",
    "CLEANING_UP",
    "REPORTING",
    "COMPLETED",
}

ALLOWED_TRANSITIONS = {
    "CREATED": {"DISCOVERING", "CLEANING_UP"},
    "DISCOVERING": {"PLANNING", "CLEANING_UP"},
    "PLANNING": {"STARTING", "ANALYZING", "WAITING_USER", "CLEANING_UP"},
    "STARTING": {"WAITING_READY", "INTERACTING", "ANALYZING", "WAITING_USER", "CLEANING_UP"},
    "WAITING_READY": {"STARTING", "INTERACTING", "VERIFYING", "ANALYZING", "WAITING_USER", "CLEANING_UP"},
    "INTERACTING": {"WAITING_READY", "VERIFYING", "ANALYZING", "WAITING_USER", "CLEANING_UP"},
    "VERIFYING": {"INTERACTING", "ANALYZING", "WAITING_USER", "CLEANING_UP"},
    "ANALYZING": {"STARTING", "INTERACTING", "VERIFYING", "WAITING_USER", "CLEANING_UP"},
    "WAITING_USER": {"CLEANING_UP"},
    "CLEANING_UP": {"REPORTING"},
    "REPORTING": set(),
    "COMPLETED": set(),
}

STATUSES = {"PASS", "FAIL", "BLOCKED", "ERROR", "TIMEOUT"}
BUSINESS_STATUSES = {"PASS", "FAIL", "NOT_RUN", "UNKNOWN"}
OWNERSHIP = {"reused", "started_by_workflow"}
PROGRAM_CLEANUP_TERMINAL = {"STOPPED", "ALREADY_EXITED", "PRESERVED", "FAILED"}
RESOURCE_CLEANUP_TERMINAL = {"REMOVED", "RETAINED", "FAILED"}
SCOPE_PATTERN = re.compile(r"^(default|acceptance|scenario:[A-Za-z0-9_.-]+|custom:[^\r\n]+)$")


def workflow_version():
    path = Path(__file__).resolve().parent.parent / "VERSION"
    return (path.read_text(encoding="utf-8").strip() or "UNKNOWN") if path.is_file() else "UNKNOWN"


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sanitize_module(value):
    value = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip()).strip("-.")
    if not value:
        raise ValueError("module cannot be empty after sanitizing")
    return value


def validate_scope(value):
    if not value or not SCOPE_PATTERN.match(value):
        raise ValueError("scope must be default, acceptance, scenario:<id>, or custom:<name>")
    return value


def validate_workflow_id(workflow_id):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+_\d{8}_\d{6}(?:_\d{2,})?", workflow_id or ""):
        raise ValueError("invalid TEST_WORKFLOW_ID")
    return workflow_id


def safe_run_dir(state_root, workflow_id):
    validate_workflow_id(workflow_id)
    return Path(state_root).resolve() / workflow_id


def atomic_write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(str(temp), str(path))


def load_state(state_root, workflow_id):
    run_dir = safe_run_dir(state_root, workflow_id)
    state_path = run_dir / "state.json"
    if not state_path.is_file():
        raise FileNotFoundError("state not found: {}".format(state_path))
    with state_path.open("r", encoding="utf-8") as handle:
        state = json.load(handle)
    if state.get("schema_version") != 2:
        raise ValueError("unsupported state schema; expected version 2")
    if state.get("test_workflow_id") != workflow_id:
        raise ValueError("state TEST_WORKFLOW_ID mismatch")
    context = state["current_context"]
    context["pending_actions"] = pending_actions(state)
    context.pop("pending_action", None)
    return run_dir, state


def pending_actions(state):
    """Read both current per-program actions and older V2 single-action states."""
    context = state.get("current_context", {})
    actions = dict(context.get("pending_actions", {}))
    legacy = context.get("pending_action")
    if legacy:
        legacy = dict(legacy)
        legacy.setdefault("scenario", context.get("scenario"))
        legacy.setdefault("step", context.get("step"))
        if legacy["program"] in actions and actions[legacy["program"]] != legacy:
            raise ValueError("conflicting legacy and per-program pending actions")
        actions[legacy["program"]] = legacy
    return actions


def save_state(run_dir, state):
    state["updated_at"] = now_iso()
    atomic_write_json(run_dir / "state.json", state)


def append_event(run_dir, state, event):
    event.setdefault("test_workflow_id", state["test_workflow_id"])
    event["record_seq"] = state.get("next_record_seq", 1)
    event.setdefault("recorded_at", now_iso())
    with (run_dir / "events.jsonl").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    state["next_record_seq"] = event["record_seq"] + 1
    save_state(run_dir, state)
    return event


def set_cleanup_failure_result(state):
    if state.get("result_candidate") != "ERROR":
        state["pre_cleanup_status"] = state.get("result_candidate")
    state["result_candidate"] = "ERROR"


def require_not_halted(state, operation):
    control = state.get("control", {})
    if control.get("halt_required"):
        raise ValueError("{} is blocked: {}; set result and enter CLEANING_UP".format(
            operation, control.get("reason")))


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def module_directory(config, module):
    if not IDENTIFIER.fullmatch(module):
        raise ValueError("invalid module ID")
    return Path(config.get("paths", {}).get("module_root", ".workflow/modules")).resolve() / module


def suite_info(root, name):
    if not IDENTIFIER.fullmatch(name):
        raise ValueError("invalid suite ID")
    path = (root if name == "default" else root / "suites" / name) / "module.json"
    module = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(module, dict) or module.get("module") != root.name:
        raise ValueError("suite module does not match {}".format(root.name))
    return {"suite": name, "status": module.get("status"), "use_for": module.get("use_for", ""),
            "module_config": str(path)}


def command_suites(args):
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    root = module_directory(config, args.module)
    names = ["default"] if (root / "module.json").is_file() else []
    names.extend(sorted(p.parent.name for p in (root / "suites").glob("*/module.json")
                        if p.parent.name != "default"))
    items = []
    for name in names:
        try:
            items.append(suite_info(root, name))
        except (ValueError, OSError) as error:
            items.append({"suite": name, "error": str(error)})
    print(json.dumps(items, ensure_ascii=False, indent=2))


def check_suite_status(status, scope):
    if status != "READY" and not (status == "UNVERIFIED" and scope == "acceptance"):
        raise ValueError("suite status {} does not allow scope {}".format(status, scope))


def command_new(args):
    module = sanitize_module(args.module)
    scope = validate_scope(args.scope)
    config_path = Path(args.config).resolve()
    with config_path.open("r", encoding="utf-8") as handle:
        config = json.load(handle)
    selection = {}
    if args.suite is not None:
        info = suite_info(module_directory(config, args.module), args.suite)
        check_suite_status(info["status"], scope)
        selection = {"suite": args.suite, "module_config": info["module_config"]}
    if args.special:
        if not IDENTIFIER.fullmatch(args.module):
            raise ValueError("invalid module ID")
        if scope == "acceptance":
            raise ValueError("special tests cannot be used for acceptance")
        if scope == "default":
            scope = "custom:special"
    limits = config.get("limits", {})
    required_limits = (
        "service_start_max_attempts",
        "environment_retry_max",
        "test_asset_adjustment_max_rounds",
    )
    for key in required_limits:
        if not isinstance(limits.get(key), int) or limits[key] < 0:
            raise ValueError("invalid workflow limit: {}".format(key))

    state_root = Path(args.state_root).resolve()
    reports_root = Path(config.get("paths", {}).get("reports_root", ".workflow/reports")).resolve()
    reports_root.mkdir(parents=True, exist_ok=True)
    base_id = "{}_{}".format(module, datetime.now().strftime("%Y%m%d_%H%M%S"))
    workflow_id = base_id
    suffix = 1
    while ((state_root / workflow_id).exists() or
           (reports_root / (workflow_id + ".md")).exists()):
        workflow_id = "{}_{:02d}".format(base_id, suffix)
        suffix += 1

    run_dir = state_root / workflow_id
    run_dir.mkdir(parents=True, exist_ok=False)
    created_at = now_iso()
    state = {
        "schema_version": 2,
        "workflow_version": workflow_version(),
        "test_workflow_id": workflow_id,
        "module": module,
        "scope": scope,
        "phase": "CREATED",
        "status": None,
        "business_status": "UNKNOWN",
        "result_candidate": None,
        "pre_cleanup_status": None,
        "result_summary": None,
        "created_at": created_at,
        "updated_at": created_at,
        "completed_at": None,
        "next_record_seq": 1,
        "current_context": {
            "scenario": None,
            "step": None,
            "pending_actions": {},
            "last_completed_action": None,
        },
        "resume_context": {
            "return_phase": None,
            "reason": None,
            "captured_at": None,
        },
        "programs": {},
        "agents": {},
        "resources": [],
        "attempts": {
            "service_start": {},
            "environment_retry": 0,
            "test_asset_adjustment": 0,
            "denied": [],
        },
        "limits": {key: limits[key] for key in required_limits},
        "cleanup": {
            "status": "NOT_STARTED",
            "started_at": None,
            "completed_at": None,
            "failures": [],
        },
        "control": {
            "halt_required": False,
            "reason": None,
            "set_at": None,
        },
        "report_path": str(reports_root / (workflow_id + ".md")),
        "report_validation": {
            "status": "NOT_VALIDATED",
            "report_path": None,
            "sha256": None,
            "validated_at": None,
            "errors": [],
        },
    }
    if args.special:
        workspace = run_dir / "temporary-suite"
        workspace.mkdir()
        selection = {"special": True, "plan": str(run_dir / "PLAN.md"),
                     "module_config": str(workspace / "module.json")}
    state.update(selection)
    atomic_write_json(run_dir / "state.json", state)
    (run_dir / "events.jsonl").touch(exist_ok=False)
    print(json.dumps({"test_workflow_id": workflow_id, "run_dir": str(run_dir),
                      "workflow_version": state["workflow_version"], **selection}, ensure_ascii=False))


def command_transition(args):
    if args.phase not in PHASES:
        raise ValueError("unknown phase: {}".format(args.phase))
    run_dir, state = load_state(args.state_root, args.workflow_id)
    previous = state["phase"]
    target = args.phase
    if (state.get("control", {}).get("halt_required") and
            previous not in ("CLEANING_UP", "REPORTING") and target != "CLEANING_UP"):
        raise ValueError("attempt limit reached; only CLEANING_UP transition is allowed")
    if target == "COMPLETED":
        raise ValueError("COMPLETED can only be entered through finish")
    if target == previous:
        raise ValueError("phase is already {}".format(target))

    if previous == "WAITING_USER" and target != "CLEANING_UP":
        expected = state["resume_context"].get("return_phase")
        if target != expected:
            raise ValueError("WAITING_USER can only return to {} or CLEANING_UP".format(expected))
    elif target not in ALLOWED_TRANSITIONS.get(previous, set()):
        raise ValueError("invalid phase transition: {} -> {}".format(previous, target))

    if target == "STARTING" and state.get("special"):
        errors = special_plan_errors(run_dir, state)
        if errors:
            raise ValueError(errors[0])

    if target == "WAITING_USER":
        if not args.message:
            raise ValueError("WAITING_USER requires a reason message")
        state["resume_context"] = {
            "return_phase": previous,
            "reason": args.message,
            "captured_at": now_iso(),
        }
    elif previous == "WAITING_USER":
        state["resume_context"] = {"return_phase": None, "reason": None, "captured_at": None}

    if target == "CLEANING_UP":
        if state.get("result_candidate") is None:
            raise ValueError("set-result is required before CLEANING_UP")
        state["cleanup"]["status"] = "IN_PROGRESS"
        state["cleanup"]["started_at"] = now_iso()
    elif target == "REPORTING":
        if state["cleanup"]["status"] not in ("COMPLETED", "PARTIAL"):
            raise ValueError("cleanup must be completed before REPORTING")
        if state["cleanup"]["status"] == "PARTIAL" and state.get("result_candidate") != "ERROR":
            raise ValueError("partial cleanup requires overall ERROR result")
        state["report_validation"] = {
            "status": "NOT_VALIDATED",
            "report_path": None,
            "sha256": None,
            "validated_at": None,
            "errors": [],
        }

    state["phase"] = target
    event = append_event(run_dir, state, {
        "type": "STATE_TRANSITION",
        "from": previous,
        "to": target,
        "summary": args.message or "",
        "observed_at": now_iso(),
    })
    print(json.dumps(event, ensure_ascii=False))


def command_set_context(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    require_not_halted(state, "set-context")
    if state["phase"] in ("CLEANING_UP", "REPORTING", "COMPLETED"):
        raise ValueError("cannot change scenario context in {}".format(state["phase"]))
    context = state["current_context"]
    context["scenario"] = args.scenario
    context["step"] = args.step
    if args.pending_action is not None:
        if not args.program:
            raise ValueError("--program is required with --pending-action")
        if args.program not in state["programs"]:
            raise ValueError("pending action program must be registered first")
        if args.program in context["pending_actions"]:
            raise ValueError("complete or reconcile this program's pending action first")
        pending = {
            "action_id": args.pending_action,
            "program": args.program,
            "scenario": args.scenario,
            "step": args.step,
            "instance_id": state["programs"][args.program]["current_instance_id"],
            "set_at": now_iso(),
        }
        attempts = state.get("case_plans", {}).get(args.scenario)
        if attempts:
            plan = attempts[-1]
            step = require_next_step(run_dir, plan, args.step, "SEND")
            if args.program != step["target"]:
                raise ValueError("program must match the planned SEND target: {}".format(step["target"]))
            pending["case_attempt"] = plan["attempt"]
        context["pending_actions"][args.program] = pending
    event = append_event(run_dir, state, {
        "type": "CONTEXT_UPDATED",
        "scenario": args.scenario,
        "step": args.step,
        "program": args.program,
        "action_id": args.pending_action,
        "observed_at": now_iso(),
        "summary": args.message or "",
    })
    print(json.dumps(event, ensure_ascii=False))


def command_plan_cases(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] in ("WAITING_USER", "CLEANING_UP", "REPORTING", "COMPLETED"):
        raise ValueError("cannot plan cases in {}".format(state["phase"]))
    config = state.get("module_config") or args.module_config
    if not config:
        raise ValueError("supply --module-config for a legacy run")
    if args.module_config and Path(args.module_config).resolve() != Path(config).resolve():
        raise ValueError("module config differs from the selected suite")
    with Path(config).open("r", encoding="utf-8") as handle:
        module = json.load(handle)
    if module.get("module") != state["module"]:
        raise ValueError("module config does not match the run")
    if state.get("suite"):
        check_suite_status(module.get("status"), state["scope"])
    case_ids = []
    plans = state.setdefault("case_plans", {})
    pending_cases = {item.get("scenario") for item in pending_actions(state).values()}
    for path in args.files:
        plan = parse_case(path, module)
        if state.get("special") and not any(step["kind"] == "EXPECT" for step in plan["steps"]):
            raise ValueError("special tests require a business EXPECT in every case")
        case_id = plan["id"]
        if case_id in case_ids or (case_id in plans and not args.retry):
            raise ValueError("case already planned: {}; use --retry for a new attempt".format(case_id))
        if case_id in pending_cases:
            raise ValueError("reconcile the pending action before replanning {}".format(case_id))
        attempts = plans.setdefault(case_id, [])
        plan["attempt"] = len(attempts) + 1
        attempts.append(plan)
        case_ids.append(case_id)
    append_event(run_dir, state, {"type": "CASES_PLANNED", "cases": case_ids})
    print(json.dumps(case_progress(run_dir, state), ensure_ascii=False, indent=2))


def command_record_check(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] not in ("STARTING", "WAITING_READY", "INTERACTING", "VERIFYING", "ANALYZING"):
        raise ValueError("cannot record a check in {}".format(state["phase"]))
    if not args.evidence.strip():
        raise ValueError("supply actual evidence or explain why it is unavailable")
    attempts = state.get("case_plans", {}).get(args.case)
    if not attempts:
        raise ValueError("case has not been planned: {}".format(args.case))
    plan = attempts[-1]
    step = require_next_step(run_dir, plan, args.step, "EXPECT")
    result = {"status": args.status, "evidence": args.evidence, "observed_at": now_iso()}
    plan["checks"][args.step] = result
    event = append_event(run_dir, state, dict(result, type="CASE_CHECK", scenario=args.case,
                                             step=args.step, source=step["target"], attempt=plan["attempt"]))
    print(json.dumps(event, ensure_ascii=False))


def command_case_progress(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    print(json.dumps(case_progress(run_dir, state), ensure_ascii=False, indent=2))


def command_reconcile_send(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] in ("CLEANING_UP", "REPORTING", "COMPLETED"):
        raise ValueError("cannot reconcile a send in {}".format(state["phase"]))
    if not args.evidence.strip():
        raise ValueError("supply evidence that the pending input took effect")
    pending = next((item for item in pending_actions(state).values()
                    if item.get("scenario") == args.case and item.get("step") == args.step), None)
    if not pending or pending.get("case_attempt") is None:
        raise ValueError("no matching pending case action")
    plan = state["case_plans"][args.case][-1]
    step = next(item for item in plan["steps"] if item["id"] == args.step)
    receipt = read_send_receipt(run_dir, plan, step)
    if (not receipt or receipt["status"] not in ("WRITING", "PARTIAL")
            or receipt.get("action_id") != pending["action_id"]
            or pending["case_attempt"] != plan["attempt"]):
        raise ValueError("no matching incomplete SEND receipt")
    reconciliations = plan.setdefault("send_reconciliations", {})
    if args.step in reconciliations:
        raise ValueError("SEND already reconciled")
    result = {"evidence": args.evidence, "observed_at": now_iso()}
    reconciliations[args.step] = result
    event = append_event(run_dir, state, dict(result, type="CASE_SEND_RECONCILED", scenario=args.case,
                                             step=args.step, attempt=plan["attempt"],
                                             action_id=pending["action_id"]))
    print(json.dumps(event, ensure_ascii=False))


def command_complete_action(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] in ("CLEANING_UP", "REPORTING", "COMPLETED"):
        raise ValueError("cannot complete actions in {}".format(state["phase"]))
    actions = state["current_context"]["pending_actions"]
    matches = [item for program, item in actions.items()
               if item.get("action_id") == args.action_id
               and (not args.program or program == args.program)]
    if len(matches) != 1:
        raise ValueError("action must match one pending action; use --program to disambiguate")
    pending = matches[0]
    completed = {
        "action_id": args.action_id,
        "program": pending.get("program"),
        "completed_at": now_iso(),
        "summary": args.summary,
    }
    state["current_context"]["last_completed_action"] = completed
    del actions[pending["program"]]
    event = append_event(run_dir, state, {
        "type": "ACTION_COMPLETED",
        "action_id": args.action_id,
        "program": pending["program"],
        "scenario": pending.get("scenario"),
        "step": pending.get("step"),
        "observed_at": completed["completed_at"],
        "summary": args.summary,
    })
    print(json.dumps(event, ensure_ascii=False))


def command_register_program(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    require_not_halted(state, "register-program")
    if state["phase"] != "STARTING":
        raise ValueError("programs must be registered in STARTING phase")
    instance = register_instance(state, args.program, args.pid, args.start_ticks,
                                 args.ownership, args.command, args.instance_id, args.log_path)
    event = append_event(run_dir, state, {
        "type": "PROGRAM_REGISTERED", "program": args.program, "instance_id": instance["instance_id"],
        "pid": args.pid, "ownership": args.ownership, "observed_at": now_iso(), "summary": args.command,
    })
    print(json.dumps({"program": args.program, "instance": instance, "event": event}, ensure_ascii=False))


def register_instance(state, program_id, pid, start_ticks, ownership, command, instance_id=None, log_paths=None):
    if pid <= 0 or start_ticks < 0:
        raise ValueError("invalid process identity")
    program = state["programs"].setdefault(program_id, {
        "instances": [],
        "current_instance_id": None,
        "controller_agent_ids": [],
        "last_event_type": None,
        "last_event_at": None,
    })
    existing = next((item for item in program["instances"]
                     if (item["pid"], item["start_ticks"]) == (pid, start_ticks)), None)
    if existing:
        if existing["ownership"] != ownership:
            raise ValueError("process identity already registered with different ownership")
        return existing
    instance_id = instance_id or "{}#{}".format(program_id, len(program["instances"]) + 1)
    if any(item["instance_id"] == instance_id for item in program["instances"]):
        raise ValueError("duplicate program instance_id")
    instance = {
        "instance_id": instance_id,
        "pid": pid,
        "ownership": ownership,
        "command": command,
        "start_ticks": start_ticks,
        "registered_at": now_iso(),
        "log_paths": log_paths or [],
        "cleanup_status": "PRESERVED" if ownership == "reused" else "PENDING",
        "cleanup_message": None,
    }
    current = next((item for item in program["instances"]
                    if item["instance_id"] == program["current_instance_id"]), None)
    program["instances"].append(instance)
    if current is None or start_ticks >= current["start_ticks"]:
        program["current_instance_id"] = instance_id
    return instance


def command_register_agent(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] != "CLEANING_UP":
        require_not_halted(state, "register-agent")
    if state["phase"] not in ("STARTING", "WAITING_READY", "INTERACTING", "VERIFYING", "ANALYZING", "CLEANING_UP"):
        raise ValueError("agents can only be registered during active execution phases")
    if args.program not in state["programs"]:
        raise ValueError("register-program is required before register-agent")
    agent = state["agents"].setdefault(args.agent_id, {
        "registered_at": now_iso(),
        "programs": {},
    })
    if args.program in agent["programs"]:
        raise ValueError("agent is already registered for this program")
    cursor = {
        "source_seq": args.source_seq,
        "last_log_path": args.log_path,
        "last_log_inode": args.log_inode,
        "last_log_offset": args.log_offset,
        "last_observed_at": None,
    }
    agent["programs"][args.program] = cursor
    controllers = state["programs"][args.program]["controller_agent_ids"]
    if args.agent_id not in controllers:
        controllers.append(args.agent_id)
    event = append_event(run_dir, state, {
        "type": "AGENT_REGISTERED",
        "agent_id": args.agent_id,
        "program": args.program,
        "observed_at": now_iso(),
        "summary": "program controller registered",
    })
    print(json.dumps({"agent_id": args.agent_id, "program": args.program, "cursor": cursor, "event": event}, ensure_ascii=False))


def command_resource(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    require_not_halted(state, "resource registration")
    if state["phase"] in ("CLEANING_UP", "REPORTING", "COMPLETED"):
        raise ValueError("cannot register resources in {}".format(state["phase"]))
    args.path = str(Path(args.path).resolve())
    if (args.kind == "fifo" and args.owner in state["programs"]
            and find_program_instance(state, args.owner, None)["ownership"] == "reused"
            and args.cleanup_required == "true"):
        raise ValueError("reused input channels must be retained, not cleaned up")
    existing = next((item for item in state["resources"]
                     if item.get("kind") == args.kind and Path(item["path"]).resolve() == Path(args.path)), None)
    if existing:
        if existing.get("owner") != args.owner or existing["cleanup_required"] != (args.cleanup_required == "true"):
            raise ValueError("resource ownership or cleanup policy conflicts with existing registration")
        print(json.dumps(existing, ensure_ascii=False))
        return
    cleanup_required = args.cleanup_required == "true"
    item = {
        "kind": args.kind,
        "path": args.path,
        "owner": args.owner,
        "created_at": now_iso(),
        "cleanup_required": cleanup_required,
        "cleanup_status": "PENDING" if cleanup_required else "RETAINED",
        "cleanup_message": None,
    }
    state["resources"].append(item)
    append_event(run_dir, state, {
        "type": "RESOURCE_REGISTERED",
        "kind": args.kind,
        "path": args.path,
        "observed_at": now_iso(),
        "summary": args.owner or "",
    })
    print(json.dumps(item, ensure_ascii=False))


def command_event(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] == "COMPLETED":
        raise ValueError("cannot append program events after completion")
    observed_at = args.observed_at or now_iso()
    source_order = "unknown"
    if args.agent_id:
        agent = state["agents"].get(args.agent_id)
        if not agent or args.program not in agent.get("programs", {}):
            raise ValueError("register-agent is required for this (agent_id, program) pair")
        cursor = agent["programs"][args.program]
        if args.source_seq is not None:
            previous_seq = cursor.get("source_seq")
            source_order = "late" if previous_seq is not None and args.source_seq <= previous_seq else "in_order"
            cursor["source_seq"] = max(previous_seq or 0, args.source_seq)
        if source_order != "late":
            previous_path = cursor.get("last_log_path")
            previous_inode = cursor.get("last_log_inode")
            previous_offset = cursor.get("last_log_offset", 0)
            log_changed = ((args.log_path is not None and previous_path not in (None, args.log_path)) or
                           (args.log_inode is not None and previous_inode not in (None, args.log_inode)))
            log_truncated = (args.log_offset_start is not None and
                             args.log_offset_start < previous_offset)
            if args.log_path is not None:
                cursor["last_log_path"] = args.log_path
            if args.log_inode is not None:
                cursor["last_log_inode"] = args.log_inode
            if args.log_offset_end is not None:
                cursor["last_log_offset"] = args.log_offset_end if (log_changed or log_truncated) else max(
                    previous_offset, args.log_offset_end)
            cursor["last_observed_at"] = observed_at
    if args.program:
        if args.program not in state["programs"]:
            raise ValueError("register-program is required before program events")
        if source_order != "late":
            state["programs"][args.program]["last_event_type"] = args.type
            state["programs"][args.program]["last_event_at"] = observed_at
    event = append_event(run_dir, state, {
        "type": args.type,
        "program": args.program,
        "agent_id": args.agent_id,
        "source_seq": args.source_seq,
        "source_order": source_order,
        "workflow_step": args.workflow_step,
        "action_id": args.action_id,
        "observed_at": observed_at,
        "log_path": args.log_path,
        "log_inode": args.log_inode,
        "log_offset_start": args.log_offset_start,
        "log_offset_end": args.log_offset_end,
        "summary": args.summary,
        "evidence": args.evidence,
    })
    print(json.dumps(event, ensure_ascii=False))


def command_increment(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    require_not_halted(state, "increment")
    if args.counter.startswith("service_start."):
        if state["phase"] != "STARTING":
            raise ValueError("service_start attempts can only increment in STARTING")
        program = args.counter.split(".", 1)[1]
        current = state["attempts"]["service_start"].get(program, 0)
        limit = state["limits"]["service_start_max_attempts"]
        setter = lambda value: state["attempts"]["service_start"].__setitem__(program, value)
    elif args.counter == "environment_retry":
        current = state["attempts"]["environment_retry"]
        limit = state["limits"]["environment_retry_max"]
        setter = lambda value: state["attempts"].__setitem__("environment_retry", value)
    elif args.counter == "test_asset_adjustment":
        current = state["attempts"]["test_asset_adjustment"]
        limit = state["limits"]["test_asset_adjustment_max_rounds"]
        setter = lambda value: state["attempts"].__setitem__("test_asset_adjustment", value)
    else:
        raise ValueError("unsupported counter")

    if state["phase"] in ("WAITING_USER", "CLEANING_UP", "REPORTING", "COMPLETED"):
        raise ValueError("cannot increment attempts in {}".format(state["phase"]))
    attempted_value = current + 1
    allowed = attempted_value <= limit
    if allowed:
        setter(attempted_value)
    else:
        state["attempts"]["denied"].append({
            "counter": args.counter,
            "attempted_value": attempted_value,
            "limit": limit,
            "denied_at": now_iso(),
        })
    event = append_event(run_dir, state, {
        "type": "ATTEMPT_ALLOWED" if allowed else "ATTEMPT_DENIED",
        "counter": args.counter,
        "value": attempted_value,
        "limit": limit,
        "allowed": allowed,
        "observed_at": now_iso(),
        "summary": args.counter,
    })
    print(json.dumps({"counter": args.counter, "value": attempted_value, "limit": limit,
                      "allowed": allowed, "event_seq": event["record_seq"]}))
    return 0 if allowed else 2


def command_set_result(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] in ("CLEANING_UP", "REPORTING", "COMPLETED"):
        raise ValueError("result must be set before CLEANING_UP")
    if args.status == "PASS" and args.business_status != "PASS":
        raise ValueError("overall PASS requires BUSINESS_STATUS PASS")
    if args.status == "FAIL" and args.business_status != "FAIL":
        raise ValueError("overall FAIL requires BUSINESS_STATUS FAIL")
    if args.business_status == "PASS" and pending_actions(state):
        raise ValueError("BUSINESS_STATUS PASS requires the pending action to be reconciled")
    if args.business_status == "PASS":
        errors = case_pass_errors(run_dir, state)
        if errors:
            raise ValueError(errors[0])
    elif args.business_status == "FAIL" and state.get("special"):
        errors = special_plan_errors(run_dir, state, require_failure=True)
        if errors:
            raise ValueError(errors[0])
    state["result_candidate"] = args.status
    state["business_status"] = args.business_status
    state["result_summary"] = args.summary
    event = append_event(run_dir, state, {
        "type": "RESULT_CANDIDATE_SET",
        "status": args.status,
        "business_status": args.business_status,
        "observed_at": now_iso(),
        "summary": args.summary,
    })
    print(json.dumps(event, ensure_ascii=False))


def find_program_instance(state, program_id, instance_id):
    program = state["programs"].get(program_id)
    if not program:
        raise ValueError("unknown program: {}".format(program_id))
    target_id = instance_id or program.get("current_instance_id")
    for instance in program["instances"]:
        if instance["instance_id"] == target_id:
            return instance
    raise ValueError("unknown program instance: {}".format(target_id))


def command_mark_cleanup(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] != "CLEANING_UP":
        raise ValueError("cleanup items can only be marked in CLEANING_UP")
    if bool(args.program) == bool(args.resource_path):
        raise ValueError("provide exactly one of --program or --resource-path")
    failure = False
    if args.program:
        instance = find_program_instance(state, args.program, args.instance_id)
        if args.status not in PROGRAM_CLEANUP_TERMINAL:
            raise ValueError("invalid program cleanup status")
        if instance["ownership"] == "reused" and args.status != "PRESERVED":
            raise ValueError("reused programs must be PRESERVED")
        if instance["ownership"] == "started_by_workflow" and args.status == "PRESERVED":
            raise ValueError("workflow-owned programs cannot be PRESERVED")
        instance["cleanup_status"] = args.status
        instance["cleanup_message"] = args.message
        item = "{}:{}".format(args.program, instance["instance_id"])
        failure = args.status == "FAILED"
        kind = "program"
    else:
        resource = next((item for item in state["resources"]
                         if Path(item["path"]).resolve() == Path(args.resource_path).resolve()), None)
        if not resource:
            raise ValueError("unknown resource path")
        if args.status not in RESOURCE_CLEANUP_TERMINAL:
            raise ValueError("invalid resource cleanup status")
        if resource["cleanup_required"] and args.status == "RETAINED":
            raise ValueError("required cleanup resource cannot be RETAINED")
        resource["cleanup_status"] = args.status
        resource["cleanup_message"] = args.message
        item = args.resource_path
        failure = args.status == "FAILED"
        kind = "resource"
    state["cleanup"]["status"] = "IN_PROGRESS"
    state["cleanup"]["completed_at"] = None
    if failure:
        state["cleanup"]["failures"].append({"kind": kind, "item": item, "message": args.message})
        set_cleanup_failure_result(state)
    event = append_event(run_dir, state, {
        "type": "CLEANUP_ITEM_MARKED",
        "kind": kind,
        "item": item,
        "status": args.status,
        "observed_at": now_iso(),
        "summary": args.message or "",
    })
    print(json.dumps(event, ensure_ascii=False))


def command_complete_cleanup(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] != "CLEANING_UP":
        raise ValueError("cleanup can only complete in CLEANING_UP")
    receipts = incomplete_launch_receipts(run_dir, state)
    if any(not item.get("invalid") for item in receipts):
        raise ValueError("recover launch receipts and their resources before completing cleanup")
    pending = []
    failures = [{"kind": "launch_receipt", "item": item["receipt_path"],
                 "message": "unresolved process/resource identity: " + item["error"]} for item in receipts]
    for program_id, program in state["programs"].items():
        for instance in program["instances"]:
            status = instance["cleanup_status"]
            expected = {"PRESERVED"} if instance["ownership"] == "reused" else {"STOPPED", "ALREADY_EXITED"}
            if status == "FAILED":
                marker = {"kind": "program", "item": "{}:{}".format(program_id, instance["instance_id"]),
                          "message": instance.get("cleanup_message")}
                if marker not in failures:
                    failures.append(marker)
            elif status not in expected:
                pending.append("program:{}:{}".format(program_id, instance["instance_id"]))
    for resource in state["resources"]:
        status = resource["cleanup_status"]
        expected = {"REMOVED"} if resource["cleanup_required"] else {"REMOVED", "RETAINED"}
        if status == "FAILED":
            marker = {"kind": "resource", "item": resource["path"], "message": resource.get("cleanup_message")}
            if marker not in failures:
                failures.append(marker)
        elif status not in expected:
            pending.append("resource:{}".format(resource["path"]))
    if pending:
        raise ValueError("cleanup still has pending items: {}".format(", ".join(pending)))
    state["cleanup"]["failures"] = failures
    state["cleanup"]["status"] = "PARTIAL" if failures else "COMPLETED"
    state["cleanup"]["completed_at"] = now_iso()
    if failures:
        set_cleanup_failure_result(state)
    event = append_event(run_dir, state, {
        "type": "CLEANUP_COMPLETED",
        "status": state["cleanup"]["status"],
        "observed_at": state["cleanup"]["completed_at"],
        "summary": args.summary or "",
    })
    print(json.dumps(event, ensure_ascii=False))


def command_validate_report(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] != "REPORTING":
        raise ValueError("report can only be finalized in REPORTING")
    report_path = Path(args.report or state["report_path"]).resolve()
    if report_path != Path(state["report_path"]).resolve():
        raise ValueError("report path must match state.report_path")
    try:
        from validate_report import parse_header, validate
        values = parse_header(report_path)
        errors = validate(report_path, values, state, run_dir)
    except Exception as error:
        errors = [str(error)]
    validation = {
        "status": "VALID" if not errors else "INVALID",
        "report_path": str(report_path),
        "sha256": file_sha256(report_path) if report_path.is_file() else None,
        "validated_at": now_iso(),
        "errors": errors,
    }
    state["report_validation"] = validation
    event = append_event(run_dir, state, {
        "type": "REPORT_VALIDATED" if not errors else "REPORT_INVALID",
        "report_path": str(report_path),
        "observed_at": validation["validated_at"],
        "summary": "valid" if not errors else "; ".join(errors),
    })
    print(json.dumps({"validation": validation, "event": event}, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


def command_finish(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] != "REPORTING":
        raise ValueError("finish requires REPORTING phase")
    if state["cleanup"]["status"] not in ("COMPLETED", "PARTIAL"):
        raise ValueError("finish requires completed cleanup protocol")
    if state["cleanup"]["status"] == "PARTIAL" and state.get("result_candidate") != "ERROR":
        raise ValueError("partial cleanup requires overall ERROR")
    validation = state["report_validation"]
    if validation.get("status") != "VALID":
        raise ValueError("finish requires a valid report")
    report_path = Path(state["report_path"]).resolve()
    if not report_path.is_file() or file_sha256(report_path) != validation.get("sha256"):
        raise ValueError("report changed after validation")
    from validate_report import parse_header, validate
    values = parse_header(report_path)
    errors = validate(report_path, values, state, run_dir)
    if errors:
        raise ValueError("report is no longer valid: {}".format("; ".join(errors)))
    if state.get("result_candidate") not in STATUSES:
        raise ValueError("missing result_candidate")
    state["phase"] = "COMPLETED"
    state["status"] = state["result_candidate"]
    state["completed_at"] = now_iso()
    event = append_event(run_dir, state, {
        "type": "WORKFLOW_COMPLETED",
        "status": state["status"],
        "business_status": state["business_status"],
        "observed_at": state["completed_at"],
        "summary": state.get("result_summary") or "",
    })
    print(json.dumps({"test_workflow_id": args.workflow_id, "status": state["status"],
                      "business_status": state["business_status"], "event": event}, ensure_ascii=False))


def read_launch_receipt(run_dir, path, workflow_id):
    path = Path(path).resolve()
    if path.parent != run_dir.resolve() or not path.match("launch.*.json"):
        raise ValueError("receipt must be a launch.*.json inside this run directory")
    receipt = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(receipt, dict) or receipt.get("test_workflow_id") != workflow_id
            or not isinstance(receipt.get("program"), str) or not receipt["program"]
            or not receipt.get("command")
            or not isinstance(receipt.get("pid"), int) or receipt["pid"] <= 0
            or not isinstance(receipt.get("start_ticks"), int) or receipt["start_ticks"] < 0):
        raise ValueError("launch receipt has incomplete or mismatched process identity")
    fifo = Path(receipt["fifo"]).resolve()
    fifo.relative_to(run_dir.resolve())
    receipt["fifo"] = str(fifo)
    receipt["receipt_path"] = str(path)
    return receipt


def incomplete_launch_receipts(run_dir, state):
    """Also find resources lost after register-program but before resource registration."""
    registered = {(program_id, item["pid"], item.get("start_ticks"))
                  for program_id, program in state["programs"].items()
                  for item in program["instances"] if item["ownership"] == "started_by_workflow"}
    resources = {(item["kind"], str(Path(item["path"]).resolve()), item.get("owner"), item["cleanup_required"])
                 for item in state["resources"]}
    missing = []
    for path in sorted(run_dir.glob("launch.*.json")):
        try:
            receipt = read_launch_receipt(run_dir, path, state["test_workflow_id"])
            identity = (receipt["program"], receipt["pid"], receipt["start_ticks"])
            instances = state["programs"].get(receipt["program"], {}).get("instances", [])
            if any((item["pid"], item["start_ticks"]) == identity[1:] and item["ownership"] != "started_by_workflow"
                   for item in instances):
                raise ValueError("receipt conflicts with registered process ownership")
            if any(kind == "fifo" and resource_path == receipt["fifo"] and (owner != receipt["program"] or not cleanup)
                   for kind, resource_path, owner, cleanup in resources):
                raise ValueError("receipt conflicts with registered resource ownership or cleanup policy")
            if (identity not in registered
                    or ("fifo", receipt["fifo"], receipt["program"], True) not in resources):
                missing.append(receipt)
        except (OSError, ValueError, TypeError, KeyError) as error:
            missing.append({"receipt_path": str(path), "invalid": True, "error": str(error)})
    return missing


def command_recover_launch(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    if state["phase"] not in ("STARTING", "CLEANING_UP"):
        raise ValueError("launch recovery requires STARTING or CLEANING_UP")
    receipt = read_launch_receipt(run_dir, args.receipt, args.workflow_id)
    program_id = receipt["program"]
    instance = register_instance(state, program_id, receipt["pid"], receipt["start_ticks"],
                                 "started_by_workflow", receipt["command"],
                                 log_paths=[receipt["console_log"]] if receipt.get("console_log") else [])
    existing = next((item for item in state["resources"] if item["kind"] == "fifo"
                     and str(Path(item["path"]).resolve()) == receipt["fifo"]), None)
    if existing:
        if existing.get("owner") != program_id or not existing["cleanup_required"]:
            raise ValueError("receipt conflicts with registered resource ownership or cleanup policy")
    else:
        state["resources"].append({
            "kind": "fifo", "path": receipt["fifo"], "owner": program_id,
            "created_at": now_iso(), "cleanup_required": True,
            "cleanup_status": "PENDING", "cleanup_message": None,
        })
    if state["phase"] == "CLEANING_UP" and (instance["cleanup_status"] == "PENDING"
            or any(item["cleanup_status"] == "PENDING" for item in state["resources"])):
        state["cleanup"].update(status="IN_PROGRESS", completed_at=None)
    event = append_event(run_dir, state, {
        "type": "LAUNCH_RECOVERED", "program": program_id,
        "instance_id": instance["instance_id"], "receipt_path": receipt["receipt_path"],
        "summary": "recovered registration only; process identity must be inspected before operation",
    })
    print(json.dumps(event, ensure_ascii=False))


def command_resume_plan(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    phase = state["phase"]
    pending_action = pending_actions(state)
    if phase == "COMPLETED":
        next_action = "none_completed"
    elif phase == "CLEANING_UP":
        next_action = "continue_cleanup"
    elif phase == "REPORTING":
        next_action = "validate_report_or_finish"
    elif state.get("control", {}).get("halt_required"):
        next_action = ("reconcile_pending_action_then_set_result_and_cleanup" if pending_action
                       else "set_result_then_enter_cleanup")
    elif phase == "WAITING_USER":
        next_action = "await_user_or_enter_cleanup"
    elif pending_action:
        next_action = "reconcile_pending_action_from_logs_before_resend"
    else:
        next_action = "verify_processes_then_resume_agents"
    processes = []
    for program_id, program in state["programs"].items():
        for instance in program["instances"]:
            processes.append({"program": program_id, **instance})
    agents = []
    for agent_id, agent in state["agents"].items():
        for program_id, cursor in agent["programs"].items():
            agents.append({"agent_id": agent_id, "program": program_id, "cursor": cursor})
    unregistered_launches = incomplete_launch_receipts(run_dir, state)
    result = {
        "test_workflow_id": args.workflow_id,
        "phase": phase,
        "current_context": state["current_context"],
        "resume_context": state["resume_context"],
        "processes_to_verify": processes,
        "agents_to_resume": agents,
        "unregistered_launch_receipts": unregistered_launches,
        "cleanup": state["cleanup"],
        "control": state["control"],
        "report_validation": state["report_validation"],
        "case_progress": case_progress(run_dir, state),
        "next_action": next_action,
        "workflow_version": state.get("workflow_version", "UNKNOWN"),
    }
    result.update({key: state[key] for key in ("module", "scope", "suite", "special", "plan", "module_config")
                   if key in state})
    print(json.dumps(result, ensure_ascii=False, indent=2))


def command_show(args):
    _, state = load_state(args.state_root, args.workflow_id)
    print(json.dumps(state, ensure_ascii=False, indent=2))


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version="fst_test_workflow " + workflow_version())
    parser.add_argument("--state-root", default=".workflow/state")
    sub = parser.add_subparsers(dest="command")
    sub.required = True

    suites = sub.add_parser("suites", help="list the module's default and named suites")
    suites.add_argument("--module", required=True)
    suites.add_argument("--config", default=".workflow/config/workflow.json")
    suites.set_defaults(func=command_suites)

    new = sub.add_parser("new")
    new.add_argument("--module", required=True)
    mode = new.add_mutually_exclusive_group()
    mode.add_argument("--suite", help="default or one named suite")
    mode.add_argument("--special", action="store_true", help="create an isolated, run-local test workspace")
    new.add_argument("--scope", default="default")
    new.add_argument("--config", default=".workflow/config/workflow.json")
    new.set_defaults(func=command_new)

    transition = sub.add_parser("transition")
    transition.add_argument("--id", dest="workflow_id", required=True)
    transition.add_argument("--phase", required=True)
    transition.add_argument("--message")
    transition.set_defaults(func=command_transition)

    context = sub.add_parser("set-context")
    context.add_argument("--id", dest="workflow_id", required=True)
    context.add_argument("--scenario", required=True)
    context.add_argument("--step", required=True)
    context.add_argument("--pending-action")
    context.add_argument("--program")
    context.add_argument("--message")
    context.set_defaults(func=command_set_context)

    plan = sub.add_parser("plan-cases")
    plan.add_argument("--id", dest="workflow_id", required=True)
    plan.add_argument("--module-config", help="required only for runs without a bound suite")
    plan.add_argument("--retry", action="store_true")
    plan.add_argument("files", nargs="+")
    plan.set_defaults(func=command_plan_cases)

    check = sub.add_parser("record-check")
    check.add_argument("--id", dest="workflow_id", required=True)
    check.add_argument("--case", required=True)
    check.add_argument("--step", required=True)
    check.add_argument("--status", choices=("PASS", "FAIL", "UNKNOWN"), required=True)
    check.add_argument("--evidence", required=True)
    check.set_defaults(func=command_record_check)

    progress = sub.add_parser("case-progress")
    progress.add_argument("--id", dest="workflow_id", required=True)
    progress.set_defaults(func=command_case_progress)

    reconcile = sub.add_parser("reconcile-send")
    reconcile.add_argument("--id", dest="workflow_id", required=True)
    reconcile.add_argument("--case", required=True)
    reconcile.add_argument("--step", required=True)
    reconcile.add_argument("--evidence", required=True)
    reconcile.set_defaults(func=command_reconcile_send)

    complete_action = sub.add_parser("complete-action")
    complete_action.add_argument("--id", dest="workflow_id", required=True)
    complete_action.add_argument("--action-id", required=True)
    complete_action.add_argument("--program")
    complete_action.add_argument("--summary", required=True)
    complete_action.set_defaults(func=command_complete_action)

    program = sub.add_parser("register-program")
    program.add_argument("--id", dest="workflow_id", required=True)
    program.add_argument("--program", required=True)
    program.add_argument("--instance-id")
    program.add_argument("--pid", type=int, required=True)
    program.add_argument("--ownership", required=True, choices=sorted(OWNERSHIP))
    program.add_argument("--command", required=True)
    program.add_argument("--start-ticks", type=int, required=True)
    program.add_argument("--log-path", action="append")
    program.set_defaults(func=command_register_program)

    recover = sub.add_parser("recover-launch")
    recover.add_argument("--id", dest="workflow_id", required=True)
    recover.add_argument("--receipt", required=True)
    recover.set_defaults(func=command_recover_launch)

    agent = sub.add_parser("register-agent")
    agent.add_argument("--id", dest="workflow_id", required=True)
    agent.add_argument("--program", required=True)
    agent.add_argument("--agent-id", required=True)
    agent.add_argument("--source-seq", type=int, default=0)
    agent.add_argument("--log-path")
    agent.add_argument("--log-inode", type=int)
    agent.add_argument("--log-offset", type=int, default=0)
    agent.set_defaults(func=command_register_agent)

    resource = sub.add_parser("resource")
    resource.add_argument("--id", dest="workflow_id", required=True)
    resource.add_argument("--kind", required=True)
    resource.add_argument("--path", required=True)
    resource.add_argument("--owner")
    resource.add_argument("--cleanup-required", choices=["true", "false"], default="true")
    resource.set_defaults(func=command_resource)

    event = sub.add_parser("event")
    event.add_argument("--id", dest="workflow_id", required=True)
    event.add_argument("--type", required=True)
    event.add_argument("--program")
    event.add_argument("--agent-id")
    event.add_argument("--source-seq", type=int)
    event.add_argument("--workflow-step")
    event.add_argument("--action-id")
    event.add_argument("--observed-at")
    event.add_argument("--log-path")
    event.add_argument("--log-inode", type=int)
    event.add_argument("--log-offset-start", type=int)
    event.add_argument("--log-offset-end", type=int)
    event.add_argument("--summary", required=True)
    event.add_argument("--evidence")
    event.set_defaults(func=command_event)

    increment = sub.add_parser("increment")
    increment.add_argument("--id", dest="workflow_id", required=True)
    increment.add_argument("--counter", required=True)
    increment.set_defaults(func=command_increment)

    result = sub.add_parser("set-result")
    result.add_argument("--id", dest="workflow_id", required=True)
    result.add_argument("--status", required=True, choices=sorted(STATUSES))
    result.add_argument("--business-status", required=True, choices=sorted(BUSINESS_STATUSES))
    result.add_argument("--summary", required=True)
    result.set_defaults(func=command_set_result)

    mark_cleanup = sub.add_parser("mark-cleanup")
    mark_cleanup.add_argument("--id", dest="workflow_id", required=True)
    mark_cleanup.add_argument("--program")
    mark_cleanup.add_argument("--instance-id")
    mark_cleanup.add_argument("--resource-path")
    mark_cleanup.add_argument("--status", required=True,
                              choices=sorted(PROGRAM_CLEANUP_TERMINAL | RESOURCE_CLEANUP_TERMINAL))
    mark_cleanup.add_argument("--message")
    mark_cleanup.set_defaults(func=command_mark_cleanup)

    complete_cleanup = sub.add_parser("complete-cleanup")
    complete_cleanup.add_argument("--id", dest="workflow_id", required=True)
    complete_cleanup.add_argument("--summary")
    complete_cleanup.set_defaults(func=command_complete_cleanup)

    validate_report = sub.add_parser("validate-report")
    validate_report.add_argument("--id", dest="workflow_id", required=True)
    validate_report.add_argument("--report")
    validate_report.set_defaults(func=command_validate_report)

    finish = sub.add_parser("finish")
    finish.add_argument("--id", dest="workflow_id", required=True)
    finish.set_defaults(func=command_finish)

    resume = sub.add_parser("resume-plan")
    resume.add_argument("--id", dest="workflow_id", required=True)
    resume.set_defaults(func=command_resume_plan)

    show = sub.add_parser("show")
    show.add_argument("--id", dest="workflow_id", required=True)
    show.set_defaults(func=command_show)
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    try:
        result = args.func(args)
        return result if isinstance(result, int) else 0
    except Exception as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
