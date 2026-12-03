#!/usr/bin/env python3
"""Linux process/FIFO/log primitives used by the AI test orchestrator."""

import argparse
import errno
import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from cases import require_next_step, send_receipt_path
from state import atomic_write_json, pending_actions, find_program_instance, validate_workflow_id, require_not_halted


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def require_linux():
    if os.name != "posix" or not Path("/proc").is_dir():
        raise RuntimeError("process/FIFO operations require the target Linux environment")


def safe_program(value):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", value or ""):
        raise ValueError("invalid program id")
    return value


def ensure_inside(path, parent):
    resolved = Path(path).resolve()
    root = Path(parent).resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        raise ValueError("path must stay inside run directory: {}".format(resolved))
    return resolved


def validated_run_dir(path, workflow_id):
    validate_workflow_id(workflow_id)
    run_dir = Path(path).resolve()
    if run_dir.name != workflow_id:
        raise ValueError("run directory name must equal TEST_WORKFLOW_ID")
    return run_dir


def load_run_state(run_dir, workflow_id):
    run_dir = validated_run_dir(run_dir, workflow_id)
    state_path = run_dir / "state.json"
    if not state_path.is_file():
        raise FileNotFoundError("state not found: {}".format(state_path))
    with state_path.open("r", encoding="utf-8") as handle:
        state = json.load(handle)
    if state.get("schema_version") != 2:
        raise ValueError("unsupported state schema; expected version 2")
    if state.get("test_workflow_id") != workflow_id:
        raise ValueError("state TEST_WORKFLOW_ID mismatch")
    return run_dir, state


def proc_info(pid):
    proc = Path("/proc") / str(pid)
    if not proc.is_dir():
        return {"pid": pid, "alive": False}
    try:
        raw_stat = (proc / "stat").read_text(encoding="utf-8", errors="replace")
        after_name = raw_stat[raw_stat.rfind(")") + 2:].split()
        start_ticks = int(after_name[19])
        if after_name[0] in ("Z", "X"):
            return {"pid": pid, "alive": False, "start_ticks": start_ticks}
        cmdline = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        try:
            executable = str((proc / "exe").resolve())
        except OSError:
            executable = None
        return {
            "pid": pid,
            "alive": True,
            "start_ticks": start_ticks,
            "cmdline": cmdline,
            "executable": executable,
            "process_group": os.getpgid(pid),
        }
    except (OSError, ValueError, IndexError) as error:
        return {"pid": pid, "alive": True, "inspection_error": str(error)}


def command_launch(args):
    require_linux()
    run_dir, state = load_run_state(args.run_dir, args.workflow_id)
    require_not_halted(state, "program launch")
    if state.get("phase") != "STARTING":
        raise ValueError("program launch requires STARTING phase")
    program = safe_program(args.program)
    registered_instances = [
        instance for instance in state.get("programs", {}).get(program, {}).get("instances", [])
        if instance.get("ownership") == "started_by_workflow"
    ]
    registered_identities = {(item.get("pid"), item.get("start_ticks")) for item in registered_instances}
    for instance in state.get("programs", {}).get(program, {}).get("instances", []):
        info = proc_info(instance["pid"])
        if info.get("alive") and (info.get("start_ticks") is None or info.get("start_ticks") == instance.get("start_ticks")):
            raise ValueError("program still alive; verify and stop the owned instance before restarting")
    for receipt_path in run_dir.glob("launch.{}.*.json".format(program)):
        try:
            with receipt_path.open("r", encoding="utf-8") as handle:
                receipt = json.load(handle)
        except (OSError, ValueError):
            raise ValueError("resolve invalid launch receipt before restarting: {}".format(receipt_path))
        if not isinstance(receipt, dict) or (receipt.get("pid"), receipt.get("start_ticks")) not in registered_identities:
            raise ValueError("recover unregistered launch receipt before restarting")
    used_starts = len(registered_instances)
    allowed_starts = state.get("attempts", {}).get("service_start", {}).get(program, 0)
    if allowed_starts <= used_starts:
        raise ValueError("state.py increment service_start.{} is required before launch".format(program))
    fifo = ensure_inside(run_dir / (program + ".stdin.fifo"), run_dir)
    console = ensure_inside(args.console_log or run_dir / (program + ".console.log"), run_dir)
    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise ValueError("missing command after --")

    if fifo.exists():
        if not stat.S_ISFIFO(fifo.stat().st_mode):
            raise ValueError("existing input path is not FIFO")
        fifo.unlink()
    os.mkfifo(str(fifo), 0o600)

    fifo_fd = None
    console_handle = None
    try:
        fifo_fd = os.open(str(fifo), os.O_RDWR)
        console_handle = console.open("ab", buffering=0)
        process = subprocess.Popen(
                command,
                cwd=args.cwd,
                stdin=fifo_fd,
                stdout=console_handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )
    except Exception:
        if fifo.exists():
            fifo.unlink()
        raise
    finally:
        if fifo_fd is not None:
            os.close(fifo_fd)
        if console_handle is not None:
            console_handle.close()

    info = proc_info(process.pid)
    info.update({
        "test_workflow_id": args.workflow_id,
        "program": program,
        "fifo": str(fifo),
        "console_log": str(console),
        "launched_at": now_iso(),
        "command": command,
    })
    receipt = run_dir / "launch.{}.{}.json".format(program, process.pid)
    receipt_tmp = receipt.with_name(receipt.name + ".tmp")
    try:
        with receipt_tmp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(info, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(receipt_tmp), str(receipt))
    except Exception:
        # A process without a durable launch receipt cannot be recovered safely.
        try:
            process_group = os.getpgid(process.pid)
            os.killpg(process_group, signal.SIGTERM)
            try:
                process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process_group, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=2.0)
        except (ProcessLookupError, OSError):
            pass
        try:
            receipt_tmp.unlink()
        except FileNotFoundError:
            pass
        try:
            fifo.unlink()
        except FileNotFoundError:
            pass
        raise
    info["launch_receipt"] = str(receipt)
    print(json.dumps(info, ensure_ascii=False))


def command_send(args):
    require_linux()
    run_dir, state = load_run_state(args.run_dir, args.workflow_id)
    require_not_halted(state, "program input")
    if state.get("phase") not in ("STARTING", "WAITING_READY", "INTERACTING", "VERIFYING"):
        raise ValueError("program input is not allowed in {}".format(state.get("phase")))
    fifo = Path(args.fifo).resolve()
    if args.program not in state.get("programs", {}):
        raise ValueError("program must be registered before input")
    pending = pending_actions(state).get(args.program)
    if (not pending or pending.get("action_id") != args.action_id
            or pending.get("program") != args.program):
        raise ValueError("FIFO input requires a matching pending_action")
    receipt_path = None
    if pending.get("case_attempt") is not None:
        plan = state["case_plans"][pending["scenario"]][-1]
        if plan["attempt"] != pending["case_attempt"]:
            raise ValueError("pending action belongs to an older case attempt")
        step = require_next_step(run_dir, plan, pending["step"], "SEND")
        if args.program != step["target"] or args.text != step["input"] or args.no_newline:
            raise ValueError("input must match the planned SEND verbatim and use its terminating newline")
        receipt_path = send_receipt_path(run_dir, plan["id"], plan["attempt"], step["id"])
    registered_fifo = any(
        item.get("kind") == "fifo" and item.get("owner") == args.program
        and Path(item.get("path", "")).resolve() == fifo
        and item.get("cleanup_status") not in ("REMOVED", "FAILED")
        for item in state.get("resources", [])
    )
    if not registered_fifo:
        raise ValueError("FIFO must be registered to this program before input")
    instance = find_program_instance(state, args.program, None)
    if pending.get("instance_id") and pending["instance_id"] != instance["instance_id"]:
        raise ValueError("pending action belongs to a different program instance; reconcile before input")
    info = proc_info(instance["pid"])
    if (not info.get("alive") or instance.get("start_ticks") is None
            or info.get("start_ticks") != instance["start_ticks"]):
        raise ValueError("program exited or PID identity changed; refusing input")
    if not fifo.exists() or not stat.S_ISFIFO(fifo.stat().st_mode):
        raise ValueError("FIFO does not exist: {}".format(fifo))
    payload = args.text.encode(args.encoding)
    if not args.no_newline and not payload.endswith(b"\n"):
        payload += b"\n"
    receipt = {
        "test_workflow_id": args.workflow_id,
        "fifo": str(fifo),
        "program": args.program,
        "action_id": args.action_id,
    }
    deadline = time.monotonic() + args.timeout
    descriptor = None
    while descriptor is None:
        try:
            descriptor = os.open(str(fifo), os.O_WRONLY | os.O_NONBLOCK)
        except OSError as error:
            if error.errno != errno.ENXIO or time.monotonic() >= deadline:
                raise
            time.sleep(0.1)
    try:
        # Verify that the registered process still reads this exact FIFO, not a stale
        # or replaced path. Interactive reuse requires a controllable stdin channel.
        stdin_stat = (Path("/proc") / str(instance["pid"]) / "fd" / "0").stat()
        fifo_stat = os.fstat(descriptor)
        if (stdin_stat.st_dev, stdin_stat.st_ino) != (fifo_stat.st_dev, fifo_stat.st_ino):
            raise ValueError("FIFO is not the current program stdin; refusing input")
        if receipt_path is not None:
            receipt.update({
                "case": plan["id"], "attempt": plan["attempt"], "step": step["id"],
                "status": "WRITING", "started_at": now_iso(),
                "input_sha256": hashlib.sha256(args.text.encode("utf-8")).hexdigest(),
                "payload_sha256": hashlib.sha256(payload).hexdigest(),
            })
            receipt_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with receipt_path.open("x", encoding="utf-8") as handle:
                    json.dump(receipt, handle, ensure_ascii=False)
                    handle.flush()
                    os.fsync(handle.fileno())
            except FileExistsError:
                raise ValueError("this SEND has a receipt; inspect it and reconcile before retrying")
        written = os.write(descriptor, payload)
        receipt.update({"bytes_written": written, "sent_at": now_iso()})
        if receipt_path is not None:
            receipt["status"] = "SENT" if written == len(payload) else "PARTIAL"
            atomic_write_json(receipt_path, receipt)
        if written != len(payload):
            raise ValueError("partial FIFO input: wrote {} of {} bytes; keep action pending, "
                             "inspect logs and do not resend the whole action".format(written, len(payload)))
    finally:
        os.close(descriptor)
    print(json.dumps(receipt, ensure_ascii=False))


def command_inspect(args):
    require_linux()
    validate_workflow_id(args.workflow_id)
    info = proc_info(args.pid)
    info["test_workflow_id"] = args.workflow_id
    print(json.dumps(info, ensure_ascii=False))


def process_group_alive(group_id):
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            raw = (proc / "stat").read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            continue
        fields = raw[raw.rfind(")") + 2:].split()
        if int(fields[2]) == group_id and fields[0] not in ("Z", "X"):
            return True
    return False


def command_stop(args):
    require_linux()
    _, state = load_run_state(args.run_dir, args.workflow_id)
    if state.get("phase") not in ("STARTING", "ANALYZING", "CLEANING_UP"):
        raise ValueError("program stop is not allowed in {}".format(state.get("phase")))
    program = state.get("programs", {}).get(args.program)
    if not program:
        raise ValueError("program is not registered in this workflow state")
    instance_id = args.instance_id or program.get("current_instance_id")
    instance = next((item for item in program.get("instances", [])
                     if item.get("instance_id") == instance_id), None)
    if not instance:
        raise ValueError("program instance is not registered in this workflow state")
    if instance.get("ownership") != "started_by_workflow":
        raise ValueError("refusing to stop a process not owned by this workflow")
    pid = instance.get("pid")
    expected_start_ticks = instance.get("start_ticks")
    if not isinstance(pid, int) or expected_start_ticks is None:
        raise ValueError("registered PID identity is incomplete")
    info = proc_info(pid)
    if not info.get("alive"):
        if args.process_group and process_group_alive(pid):
            raise ValueError("leader exited but process group remains; verify remaining identities before cleanup")
        info["test_workflow_id"] = args.workflow_id
        print(json.dumps(info, ensure_ascii=False))
        return
    if info.get("start_ticks") != expected_start_ticks:
        raise ValueError("PID identity changed; refusing to stop")

    signal_value = getattr(signal, "SIG" + args.signal)
    target_kind = "pid"
    if args.process_group and info.get("process_group") == pid:
        os.killpg(pid, signal_value)
        target_kind = "process_group"
    else:
        os.kill(pid, signal_value)

    deadline = time.monotonic() + args.grace
    still_alive = (lambda: process_group_alive(pid)) if target_kind == "process_group" else (lambda: proc_info(pid).get("alive"))
    while time.monotonic() < deadline and still_alive():
        time.sleep(0.1)
    result = proc_info(pid)
    if target_kind == "process_group":
        result["group_alive"] = process_group_alive(pid)
    result.update({
        "test_workflow_id": args.workflow_id,
        "program": args.program,
        "instance_id": instance_id,
        "signal": args.signal,
        "target_kind": target_kind,
        "requested_at": now_iso(),
    })
    print(json.dumps(result, ensure_ascii=False))
    if result.get("alive") or result.get("group_alive"):
        return 2


def command_remove_fifo(args):
    require_linux()
    run_dir, state = load_run_state(args.run_dir, args.workflow_id)
    if state.get("phase") != "CLEANING_UP":
        raise ValueError("FIFO removal requires CLEANING_UP phase")
    fifo = ensure_inside(args.fifo, run_dir)
    if not any(item["kind"] == "fifo" and Path(item["path"]).resolve() == fifo
               and item["cleanup_required"] for item in state.get("resources", [])):
        raise ValueError("FIFO is not registered for cleanup")
    if not fifo.exists():
        print(json.dumps({
            "test_workflow_id": args.workflow_id,
            "fifo": str(fifo),
            "removed": False,
            "reason": "missing",
        }))
        return
    if not stat.S_ISFIFO(fifo.stat().st_mode):
        raise ValueError("refusing to remove non-FIFO path")
    fifo.unlink()
    print(json.dumps({"test_workflow_id": args.workflow_id, "fifo": str(fifo), "removed": True}))


def command_log_slice(args):
    validate_workflow_id(args.workflow_id)
    path = Path(args.path).resolve()
    if not path.is_file():
        raise FileNotFoundError("log not found: {}".format(path))
    if args.max_bytes <= 0:
        raise ValueError("max-bytes must be positive")
    with path.open("rb") as handle:
        current = os.fstat(handle.fileno())
        offset = max(args.offset, 0)
        rotated = args.inode is not None and args.inode != current.st_ino
        truncated = current.st_size < offset
        if rotated or truncated:
            offset = 0
        handle.seek(offset)
        data = handle.read(args.max_bytes)
        next_offset = handle.tell()
    result = {
        "test_workflow_id": args.workflow_id,
        "path": str(path),
        "inode": current.st_ino,
        "offset_start": offset,
        "offset_end": next_offset,
        "more_available": current.st_size > next_offset,
        "rotated": rotated,
        "truncated": truncated,
        "content": data.decode(args.encoding, "replace"),
    }
    print(json.dumps(result, ensure_ascii=False))


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command_name")
    sub.required = True

    launch = sub.add_parser("launch")
    launch.add_argument("--id", dest="workflow_id", required=True)
    launch.add_argument("--run-dir", required=True)
    launch.add_argument("--program", required=True)
    launch.add_argument("--cwd")
    launch.add_argument("--console-log")
    launch.add_argument("command", nargs=argparse.REMAINDER)
    launch.set_defaults(func=command_launch)

    send = sub.add_parser("send")
    send.add_argument("--id", dest="workflow_id", required=True)
    send.add_argument("--run-dir", required=True)
    send.add_argument("--fifo", required=True)
    send.add_argument("--program", required=True)
    send.add_argument("--action-id", required=True)
    send.add_argument("--text", required=True)
    send.add_argument("--no-newline", action="store_true")
    send.add_argument("--encoding", default="utf-8")
    send.add_argument("--timeout", type=float, default=3.0)
    send.set_defaults(func=command_send)

    inspect = sub.add_parser("inspect")
    inspect.add_argument("--id", dest="workflow_id", required=True)
    inspect.add_argument("--pid", type=int, required=True)
    inspect.set_defaults(func=command_inspect)

    stop = sub.add_parser("stop")
    stop.add_argument("--id", dest="workflow_id", required=True)
    stop.add_argument("--run-dir", required=True)
    stop.add_argument("--program", required=True)
    stop.add_argument("--instance-id")
    stop.add_argument("--signal", choices=["INT", "TERM", "KILL"], default="TERM")
    stop.add_argument("--grace", type=float, default=5.0)
    stop.add_argument("--process-group", action="store_true")
    stop.set_defaults(func=command_stop)

    remove_fifo = sub.add_parser("remove-fifo")
    remove_fifo.add_argument("--id", dest="workflow_id", required=True)
    remove_fifo.add_argument("--run-dir", required=True)
    remove_fifo.add_argument("--fifo", required=True)
    remove_fifo.set_defaults(func=command_remove_fifo)

    log_slice = sub.add_parser("log-slice")
    log_slice.add_argument("--id", dest="workflow_id", required=True)
    log_slice.add_argument("--path", required=True)
    log_slice.add_argument("--offset", type=int, default=0)
    log_slice.add_argument("--inode", type=int)
    log_slice.add_argument("--max-bytes", type=int, default=16384)
    log_slice.add_argument("--encoding", default="utf-8")
    log_slice.set_defaults(func=command_log_slice)
    return parser


def main():
    args = build_parser().parse_args()
    try:
        result = args.func(args)
        return result if isinstance(result, int) else 0
    except Exception as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
