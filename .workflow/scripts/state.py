#!/usr/bin/env python3
"""Deterministic state/event helper for the Claude-driven test workflow."""

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path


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
    "REPORTING",
    "CLEANING_UP",
    "COMPLETED",
}
STATUSES = {"PASS", "FAIL", "BLOCKED", "ERROR", "TIMEOUT"}
OWNERSHIP = {"reused", "started_by_workflow"}


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sanitize_module(value):
    value = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip()).strip("-.")
    if not value:
        raise ValueError("module cannot be empty after sanitizing")
    return value


def safe_run_dir(state_root, workflow_id):
    if not workflow_id or Path(workflow_id).name != workflow_id:
        raise ValueError("invalid TEST_WORKFLOW_ID")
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
        return run_dir, json.load(handle)


def save_state(run_dir, state):
    state["updated_at"] = now_iso()
    atomic_write_json(run_dir / "state.json", state)


def append_event(run_dir, state, event):
    event.setdefault("test_workflow_id", state["test_workflow_id"])
    event["record_seq"] = state.get("next_record_seq", state.get("next_event_seq", 1))
    event.setdefault("recorded_at", now_iso())
    with (run_dir / "events.jsonl").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    state["next_record_seq"] = event["record_seq"] + 1
    save_state(run_dir, state)
    return event


def command_new(args):
    module = sanitize_module(args.module)
    state_root = Path(args.state_root).resolve()
    feedback_root = Path(args.feedback_root).resolve()
    feedback_root.mkdir(parents=True, exist_ok=True)
    base_id = "{}_{}".format(module, datetime.now().strftime("%Y%m%d_%H%M%S"))
    workflow_id = base_id
    suffix = 1
    while (state_root / workflow_id).exists() or (feedback_root / (workflow_id + ".md")).exists():
        workflow_id = "{}_{:02d}".format(base_id, suffix)
        suffix += 1

    run_dir = state_root / workflow_id
    run_dir.mkdir(parents=True, exist_ok=False)
    state = {
        "schema_version": 1,
        "test_workflow_id": workflow_id,
        "module": module,
        "scope": args.scope,
        "phase": "CREATED",
        "status": None,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "next_record_seq": 1,
        "programs": {},
        "agents": {},
        "resources": [],
        "attempts": {
            "service_start": {},
            "environment_retry": 0,
            "test_asset_adjustment": 0,
        },
        "report_path": str(feedback_root / (workflow_id + ".md")),
    }
    atomic_write_json(run_dir / "state.json", state)
    (run_dir / "events.jsonl").touch(exist_ok=False)
    print(json.dumps({"test_workflow_id": workflow_id, "run_dir": str(run_dir)}, ensure_ascii=False))


def command_transition(args):
    if args.phase not in PHASES:
        raise ValueError("unknown phase: {}".format(args.phase))
    run_dir, state = load_state(args.state_root, args.workflow_id)
    previous = state.get("phase")
    state["phase"] = args.phase
    append_event(run_dir, state, {
        "type": "STATE_TRANSITION",
        "from": previous,
        "to": args.phase,
        "summary": args.message or "",
        "observed_at": now_iso(),
    })
    print(json.dumps({"phase": args.phase}, ensure_ascii=False))


def command_register_program(args):
    if args.ownership not in OWNERSHIP:
        raise ValueError("invalid ownership")
    run_dir, state = load_state(args.state_root, args.workflow_id)
    state["programs"][args.program] = {
        "pid": args.pid,
        "ownership": args.ownership,
        "command": args.command,
        "start_ticks": args.start_ticks,
        "registered_at": now_iso(),
        "log_paths": args.log_path or [],
        "controller_agent_id": state["programs"].get(args.program, {}).get("controller_agent_id"),
    }
    save_state(run_dir, state)
    print(json.dumps(state["programs"][args.program], ensure_ascii=False))


def command_register_agent(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    state["agents"][args.agent_id] = {
        "program": args.program,
        "source_seq": args.source_seq,
        "last_log_path": args.log_path,
        "last_log_inode": args.log_inode,
        "last_log_offset": args.log_offset,
        "registered_at": now_iso(),
    }
    program = state["programs"].setdefault(args.program, {})
    program["controller_agent_id"] = args.agent_id
    save_state(run_dir, state)
    print(json.dumps(state["agents"][args.agent_id], ensure_ascii=False))


def command_resource(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    item = {"kind": args.kind, "path": args.path, "owner": args.owner, "created_at": now_iso()}
    if not any(existing.get("kind") == args.kind and existing.get("path") == args.path
               for existing in state["resources"]):
        state["resources"].append(item)
    save_state(run_dir, state)
    print(json.dumps(item, ensure_ascii=False))


def command_event(args):
    run_dir, state = load_state(args.state_root, args.workflow_id)
    observed_at = args.observed_at or now_iso()
    source_order = "unknown"
    if args.agent_id:
        agent = state["agents"].setdefault(args.agent_id, {"program": args.program})
        agent["program"] = args.program or agent.get("program")
        if args.source_seq is not None:
            previous_seq = agent.get("source_seq")
            source_order = "late" if previous_seq is not None and args.source_seq <= previous_seq else "in_order"
            agent["source_seq"] = max(previous_seq or 0, args.source_seq)
        if args.log_path is not None:
            agent["last_log_path"] = args.log_path
        previous_inode = agent.get("last_log_inode")
        if args.log_inode is not None:
            agent["last_log_inode"] = args.log_inode
        if args.log_offset_end is not None:
            if args.log_inode is not None and previous_inode not in (None, args.log_inode):
                agent["last_log_offset"] = args.log_offset_end
            else:
                agent["last_log_offset"] = max(agent.get("last_log_offset", 0), args.log_offset_end)
        agent["last_observed_at"] = observed_at
    if args.program:
        program = state["programs"].setdefault(args.program, {})
        program["last_event_type"] = args.type
        program["last_event_at"] = observed_at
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
    if args.counter.startswith("service_start."):
        program = args.counter.split(".", 1)[1]
        current = state["attempts"]["service_start"].get(program, 0) + 1
        state["attempts"]["service_start"][program] = current
    elif args.counter in ("environment_retry", "test_asset_adjustment"):
        current = state["attempts"].get(args.counter, 0) + 1
        state["attempts"][args.counter] = current
    else:
        raise ValueError("unsupported counter")
    save_state(run_dir, state)
    allowed = args.limit is None or current <= args.limit
    print(json.dumps({"counter": args.counter, "value": current, "limit": args.limit, "allowed": allowed}))
    if not allowed:
        return 2
    return 0


def command_finish(args):
    if args.status not in STATUSES:
        raise ValueError("invalid status")
    run_dir, state = load_state(args.state_root, args.workflow_id)
    state["phase"] = "COMPLETED"
    state["status"] = args.status
    if args.report:
        state["report_path"] = args.report
    state["completed_at"] = now_iso()
    append_event(run_dir, state, {
        "type": "WORKFLOW_COMPLETED",
        "status": args.status,
        "observed_at": now_iso(),
        "summary": args.summary or "",
    })
    print(json.dumps({"test_workflow_id": args.workflow_id, "status": args.status}, ensure_ascii=False))


def command_show(args):
    _, state = load_state(args.state_root, args.workflow_id)
    print(json.dumps(state, ensure_ascii=False, indent=2))


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-root", default=".workflow/state")
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new")
    new.add_argument("--module", required=True)
    new.add_argument("--scope", default="default")
    new.add_argument("--feedback-root", default=".workflow/feedback")
    new.set_defaults(func=command_new)

    transition = sub.add_parser("transition")
    transition.add_argument("--id", dest="workflow_id", required=True)
    transition.add_argument("--phase", required=True)
    transition.add_argument("--message")
    transition.set_defaults(func=command_transition)

    program = sub.add_parser("register-program")
    program.add_argument("--id", dest="workflow_id", required=True)
    program.add_argument("--program", required=True)
    program.add_argument("--pid", type=int, required=True)
    program.add_argument("--ownership", required=True, choices=sorted(OWNERSHIP))
    program.add_argument("--command", required=True)
    program.add_argument("--start-ticks", type=int)
    program.add_argument("--log-path", action="append")
    program.set_defaults(func=command_register_program)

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
    increment.add_argument("--limit", type=int)
    increment.set_defaults(func=command_increment)

    finish = sub.add_parser("finish")
    finish.add_argument("--id", dest="workflow_id", required=True)
    finish.add_argument("--status", required=True, choices=sorted(STATUSES))
    finish.add_argument("--report")
    finish.add_argument("--summary")
    finish.set_defaults(func=command_finish)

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
