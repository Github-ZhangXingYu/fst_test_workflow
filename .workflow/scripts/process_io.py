#!/usr/bin/env python3
"""Linux process/FIFO/log primitives used by the AI test orchestrator."""

import argparse
import errno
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


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def require_linux():
    if os.name != "posix" or not Path("/proc").is_dir():
        raise RuntimeError("process/FIFO operations require the target Linux environment")


def safe_program(value):
    result = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip()).strip("-.")
    if not result:
        raise ValueError("invalid program id")
    return result


def ensure_inside(path, parent):
    resolved = Path(path).resolve()
    root = Path(parent).resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        raise ValueError("path must stay inside run directory: {}".format(resolved))
    return resolved


def validate_workflow_id(workflow_id):
    if not workflow_id or Path(workflow_id).name != workflow_id:
        raise ValueError("invalid TEST_WORKFLOW_ID")
    return workflow_id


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
    run_dir, _ = load_run_state(args.run_dir, args.workflow_id)
    program = safe_program(args.program)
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

    fifo_fd = os.open(str(fifo), os.O_RDWR)
    console_handle = console.open("ab", buffering=0)
    try:
        try:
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
            fifo.unlink()
            raise
    finally:
        os.close(fifo_fd)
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
    print(json.dumps(info, ensure_ascii=False))


def command_send(args):
    require_linux()
    run_dir, _ = load_run_state(args.run_dir, args.workflow_id)
    fifo = ensure_inside(args.fifo, run_dir)
    if not fifo.exists() or not stat.S_ISFIFO(fifo.stat().st_mode):
        raise ValueError("FIFO does not exist: {}".format(fifo))
    payload = args.text.encode(args.encoding)
    if not args.no_newline and not payload.endswith(b"\n"):
        payload += b"\n"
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
        written = os.write(descriptor, payload)
    finally:
        os.close(descriptor)
    print(json.dumps({
        "test_workflow_id": args.workflow_id,
        "fifo": str(fifo),
        "bytes_written": written,
        "sent_at": now_iso(),
    }))


def command_inspect(args):
    require_linux()
    validate_workflow_id(args.workflow_id)
    info = proc_info(args.pid)
    info["test_workflow_id"] = args.workflow_id
    print(json.dumps(info, ensure_ascii=False))


def command_stop(args):
    require_linux()
    _, state = load_run_state(args.run_dir, args.workflow_id)
    program = state.get("programs", {}).get(args.program)
    if not program:
        raise ValueError("program is not registered in this workflow state")
    if program.get("ownership") != "started_by_workflow":
        raise ValueError("refusing to stop a process not owned by this workflow")
    pid = program.get("pid")
    expected_start_ticks = program.get("start_ticks")
    if not isinstance(pid, int) or expected_start_ticks is None:
        raise ValueError("registered PID identity is incomplete")
    info = proc_info(pid)
    if not info.get("alive"):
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
    while time.monotonic() < deadline and proc_info(pid).get("alive"):
        time.sleep(0.1)
    result = proc_info(pid)
    result.update({
        "test_workflow_id": args.workflow_id,
        "program": args.program,
        "signal": args.signal,
        "target_kind": target_kind,
        "requested_at": now_iso(),
    })
    print(json.dumps(result, ensure_ascii=False))
    if result.get("alive"):
        return 2


def command_remove_fifo(args):
    require_linux()
    run_dir, _ = load_run_state(args.run_dir, args.workflow_id)
    fifo = ensure_inside(args.fifo, run_dir)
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
    current = path.stat()
    offset = max(args.offset, 0)
    rotated = args.inode is not None and args.inode != current.st_ino
    truncated = current.st_size < offset
    if rotated or truncated:
        offset = 0
    with path.open("rb") as handle:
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
    sub = parser.add_subparsers(dest="command_name", required=True)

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
