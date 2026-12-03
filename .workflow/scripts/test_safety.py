#!/usr/bin/env python3
"""Focused regressions for interleaved actions, recovery and FIFO boundaries."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import process_io
import state
import validate_report


class WorkflowSafetyTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="workflow-safety-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state_root = self.root / "state"
        config = self.root / "workflow.json"
        config.write_text(json.dumps({
            "paths": {"reports_root": str(self.root / "reports")},
            "limits": {"service_start_max_attempts": 2, "environment_retry_max": 1,
                       "test_asset_adjustment_max_rounds": 2},
        }), encoding="utf-8")
        created = self.call("new", "--module", "demo", "--config", str(config))
        self.workflow_id = created["test_workflow_id"]
        self.run_dir = Path(created["run_dir"])
        for phase in ("DISCOVERING", "PLANNING", "STARTING"):
            self.call("transition", "--phase", phase)
        for name, pid in (("a", "101"), ("b", "102")):
            self.call("register-program", "--program", name, "--pid", pid,
                      "--start-ticks", "11", "--ownership", "reused", "--command", name)

    def call(self, command, *args):
        argv = ["--state-root", str(self.state_root), command]
        if command != "new":
            argv += ["--id", self.workflow_id]
        parsed = state.build_parser().parse_args(argv + list(args))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            parsed.func(parsed)
        return json.loads(output.getvalue())

    def read(self):
        return json.loads((self.run_dir / "state.json").read_text(encoding="utf-8"))

    def write(self, value):
        (self.run_dir / "state.json").write_text(json.dumps(value), encoding="utf-8")

    def action(self, program, step="request", action_id="shared"):
        self.call("set-context", "--scenario", "subscription", "--step", step,
                  "--program", program, "--pending-action", action_id)

    def cleanup_phase(self):
        self.call("set-result", "--status", "ERROR", "--business-status", "UNKNOWN",
                  "--summary", "interrupted")
        self.call("transition", "--phase", "CLEANING_UP")

    def receipt(self, program="worker", pid=201):
        value = {"test_workflow_id": self.workflow_id, "program": program,
                 "pid": pid, "start_ticks": 21, "command": [program],
                 "fifo": str(self.run_dir / (program + ".stdin.fifo")),
                 "console_log": str(self.run_dir / (program + ".console.log"))}
        path = self.run_dir / ("launch.{}.{}.json".format(program, pid))
        path.write_text(json.dumps(value), encoding="utf-8")
        return path, value

    def test_interleaved_actions_keep_program_context_and_block_premature_pass(self):
        self.action("a", "subscribe")
        self.action("b", "publish")
        with self.assertRaisesRegex(ValueError, "this program's pending"):
            self.action("a", "another")
        with self.assertRaisesRegex(ValueError, "disambiguate"):
            self.call("complete-action", "--action-id", "shared", "--summary", "done")
        event = self.call("complete-action", "--program", "a", "--action-id", "shared",
                          "--summary", "received push")
        self.assertEqual((event["program"], event["step"]), ("a", "subscribe"))
        self.assertEqual(set(self.read()["current_context"]["pending_actions"]), {"b"})
        with self.assertRaisesRegex(ValueError, "pending action"):
            self.call("set-result", "--status", "PASS", "--business-status", "PASS",
                      "--summary", "premature")
        self.call("complete-action", "--program", "b", "--action-id", "shared",
                  "--summary", "published")
        self.call("set-result", "--status", "PASS", "--business-status", "PASS", "--summary", "done")

    def test_legacy_pending_is_preserved_and_completable(self):
        value = self.read()
        value["current_context"].pop("pending_actions")
        value["current_context"].update({"scenario": "old", "step": "old-step",
            "pending_action": {"program": "a", "action_id": "old-action", "set_at": state.now_iso()}})
        self.write(value)
        plan = self.call("resume-plan")
        self.assertEqual(plan["current_context"]["pending_actions"]["a"]["step"], "old-step")
        self.action("b")
        event = self.call("complete-action", "--action-id", "old-action", "--summary", "reconciled")
        self.assertEqual(event["scenario"], "old")
        self.assertEqual(set(self.read()["current_context"]["pending_actions"]), {"b"})

    def test_cleanup_recovers_receipt_even_when_halted_and_is_idempotent(self):
        receipt, value = self.receipt()
        self.cleanup_phase()
        halted = self.read()
        halted["control"]["halt_required"] = True
        self.write(halted)
        with self.assertRaisesRegex(ValueError, "recover launch"):
            self.call("complete-cleanup")
        self.call("recover-launch", "--receipt", str(receipt))
        self.call("register-agent", "--program", "worker", "--agent-id", "cleanup-agent")
        self.call("mark-cleanup", "--program", "worker", "--status", "ALREADY_EXITED")
        self.call("mark-cleanup", "--resource-path", value["fifo"], "--status", "REMOVED")
        before = self.read()
        self.call("recover-launch", "--receipt", str(receipt))
        after = self.read()
        self.assertEqual(before["programs"], after["programs"])
        self.assertEqual(before["resources"], after["resources"])
        self.assertEqual(self.call("resume-plan")["unregistered_launch_receipts"], [])
        self.call("complete-cleanup")

    def test_registered_process_with_missing_resources_is_detected(self):
        receipt, _ = self.receipt()
        self.call("register-program", "--program", "worker", "--pid", "201", "--start-ticks", "21",
                  "--ownership", "started_by_workflow", "--command", "worker")
        self.assertEqual(len(self.call("resume-plan")["unregistered_launch_receipts"]), 1)
        self.cleanup_phase()
        self.call("recover-launch", "--receipt", str(receipt))
        self.assertEqual(len(self.read()["programs"]["worker"]["instances"]), 1)
        self.assertEqual(len(self.read()["resources"]), 1)

    def test_recovered_retry_becomes_current_and_old_receipt_cannot_replace_it(self):
        first, _ = self.receipt(pid=201)
        second, value = self.receipt(pid=202)
        value["start_ticks"] = 22
        second.write_text(json.dumps(value), encoding="utf-8")
        self.call("recover-launch", "--receipt", str(first))
        self.call("recover-launch", "--receipt", str(second))
        current = self.read()["programs"]["worker"]["current_instance_id"]
        self.assertEqual(state.find_program_instance(self.read(), "worker", current)["pid"], 202)
        self.call("recover-launch", "--receipt", str(first))
        self.assertEqual(self.read()["programs"]["worker"]["current_instance_id"], current)

    def test_report_rejects_unresolved_action_in_old_and_new_state(self):
        self.action("a")
        value = self.read()
        value.update(phase="REPORTING", result_candidate="PASS", business_status="PASS")
        value["cleanup"]["status"] = "COMPLETED"
        header = {"TEST_WORKFLOW_ID": self.workflow_id, "MODULE": "demo", "SCOPE": "default",
                  "STATUS": "PASS", "BUSINESS_STATUS": "PASS", "CODE_REVISION": "test",
                  "START_TIME": value["created_at"], "END_TIME": value["created_at"],
                  "TOTAL": "1", "PASSED": "1", "FAILED": "0", "SKIPPED": "0", "SUMMARY": "test"}
        for legacy in (False, True):
            if legacy:
                action = value["current_context"].pop("pending_actions")["a"]
                value["current_context"]["pending_action"] = action
            errors = validate_report.validate(value["report_path"], header, value)
            self.assertIn("BUSINESS_STATUS PASS requires no unresolved pending action", errors)

    def test_recovery_resource_conflict_does_not_change_state(self):
        receipt, value = self.receipt()
        self.call("resource", "--kind", "fifo", "--path", value["fifo"], "--owner", "b", "--cleanup-required", "false")
        before = self.read()
        with self.assertRaisesRegex(ValueError, "resource ownership"):
            self.call("recover-launch", "--receipt", str(receipt))
        self.assertEqual(before, self.read())
        self.cleanup_phase()
        self.call("complete-cleanup")
        self.assertEqual(self.read()["cleanup"]["status"], "PARTIAL")

    def test_foreign_or_escaped_receipt_is_rejected_without_state_change(self):
        receipt, value = self.receipt()
        original = self.read()
        for changes in ({"test_workflow_id": "another-run"}, {"fifo": str(self.root / "outside.fifo")}):
            receipt.write_text(json.dumps(dict(value, **changes)), encoding="utf-8")
            with self.assertRaises(ValueError):
                self.call("recover-launch", "--receipt", str(receipt))
            self.assertEqual(original, self.read())
        self.assertTrue(self.call("resume-plan")["unregistered_launch_receipts"][0]["invalid"])

    def plan_case(self, content):
        module = self.root / "module.json"
        module.write_text(json.dumps({
            "module": "demo",
            "programs": [{"id": name, "input_mode": "fifo"} for name in ("a", "b")],
        }), encoding="utf-8")
        case = self.root / "example.case"
        case.write_text(content, encoding="utf-8")
        return self.call("plan-cases", "--module-config", str(module), str(case))

    def prepare_send(self, planned=False):
        fifo = self.root / "reused.stdin.fifo"
        fifo.touch()
        self.call("resource", "--kind", "fifo", "--path", str(fifo), "--owner", "a", "--cleanup-required", "false")
        if planned:
            self.plan_case("# 菜单\nCASE menu\nSEND S01 a | hello\nEXPECT S02 b AFTER S01 | accepted\n")
            self.call("set-context", "--scenario", "menu", "--step", "S01",
                      "--program", "a", "--pending-action", "shared")
        else:
            self.action("a")
        args = process_io.build_parser().parse_args([
            "send", "--id", self.workflow_id, "--run-dir", str(self.run_dir),
            "--program", "a", "--fifo", str(fifo), "--action-id", "shared", "--text", "hello",
        ])
        return args

    def mocked_send(self, args, *, ticks=11, stdin_inode=7, written=6):
        real_stat = Path.stat

        def path_stat(path, *pos, **kw):
            if path.as_posix().endswith("/proc/101/fd/0"):
                return SimpleNamespace(st_dev=1, st_ino=stdin_inode)
            return real_stat(path, *pos, **kw)

        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(process_io, "require_linux"))
            stack.enter_context(patch.object(process_io, "proc_info", return_value={"alive": True, "start_ticks": ticks}))
            stack.enter_context(patch.object(process_io.stat, "S_ISFIFO", return_value=True))
            stack.enter_context(patch.object(Path, "stat", path_stat))
            stack.enter_context(patch.object(process_io.os, "open", return_value=42))
            stack.enter_context(patch.object(process_io.os, "O_NONBLOCK", 2048, create=True))
            stack.enter_context(patch.object(process_io.os, "close"))
            stack.enter_context(patch.object(process_io.os, "fstat", return_value=SimpleNamespace(st_dev=1, st_ino=7)))
            writer = stack.enter_context(patch.object(process_io.os, "write", return_value=written))
            output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            try:
                process_io.command_send(args)
            except ValueError:
                if written == 6:
                    writer.assert_not_called()
                raise
            writer.assert_called_once_with(42, b"hello\n")
            return json.loads(output.getvalue())

    def test_fifo_rejects_wrong_owner_changed_pid_and_wrong_stdin(self):
        args = self.prepare_send()
        original = self.read()
        wrong_owner = self.read()
        wrong_owner["resources"][0]["owner"] = "b"
        self.write(wrong_owner)
        with self.assertRaisesRegex(ValueError, "registered to this program"):
            self.mocked_send(args)
        self.write(original)
        with self.assertRaisesRegex(ValueError, "PID identity changed"):
            self.mocked_send(args, ticks=12)
        with self.assertRaisesRegex(ValueError, "current program stdin"):
            self.mocked_send(args, stdin_inode=8)

    def test_fifo_partial_write_keeps_action_pending(self):
        args = self.prepare_send()
        with self.assertRaisesRegex(ValueError, "partial FIFO input: wrote 2 of 6"):
            self.mocked_send(args, written=2)
        self.assertIn("a", self.read()["current_context"]["pending_actions"])

    def test_fifo_old_pending_action_cannot_target_restarted_instance(self):
        args = self.prepare_send()
        self.call("register-program", "--program", "a", "--pid", "103", "--start-ticks", "12",
                  "--ownership", "started_by_workflow", "--command", "a")
        with self.assertRaisesRegex(ValueError, "different program instance"):
            self.mocked_send(args)

    def test_fifo_complete_write_returns_receipt(self):
        args = self.prepare_send()
        self.assertEqual(self.mocked_send(args)["bytes_written"], 6)

    def test_case_checks_alias_order_and_literal_input(self):
        for content, message in (
            ("SEND S01 missing | hello\n", "unknown or noninteractive program"),
            ("EXPECT S01 b AFTER S02 | ready\n", "earlier SEND"),
            ("SEND S01 a | hello\nEXPECT S01 a | ready\n", "duplicate step"),
        ):
            with self.assertRaisesRegex(ValueError, message):
                self.plan_case("CASE menu\n" + content)
        plan = self.plan_case("CASE menu\nSEND S01 a |  hello | # literal  \n")
        self.assertEqual(plan["menu"]["steps"][0]["input"], " hello | # literal  ")
        with self.assertRaisesRegex(ValueError, "planned SEND target"):
            self.call("set-context", "--scenario", "menu", "--step", "S01",
                      "--program", "b", "--pending-action", "shared")

    def test_planned_receipt_and_check_gate_business_pass(self):
        args = self.prepare_send(planned=True)
        with self.assertRaisesRegex(ValueError, "case menu is at step S01"):
            self.call("record-check", "--case", "menu", "--step", "S02",
                      "--status", "PASS", "--evidence", "service.log:1")
        args.text = "changed"
        with self.assertRaisesRegex(ValueError, "planned SEND verbatim"):
            self.mocked_send(args)
        args.text = "hello"
        self.assertEqual(self.mocked_send(args)["status"], "SENT")
        with self.assertRaisesRegex(ValueError, "SENT"):
            self.mocked_send(args)
        self.call("complete-action", "--program", "a", "--action-id", "shared", "--summary", "accepted")
        with self.assertRaisesRegex(ValueError, "S02 requires PASS"):
            self.call("set-result", "--status", "PASS", "--business-status", "PASS", "--summary", "done")
        self.call("record-check", "--case", "menu", "--step", "S02",
                  "--status", "PASS", "--evidence", "service.log:1: accepted")
        self.call("set-result", "--status", "PASS", "--business-status", "PASS", "--summary", "done")

    def test_partial_case_write_is_reconciled_from_evidence_before_progress(self):
        args = self.prepare_send(planned=True)
        with self.assertRaisesRegex(ValueError, "partial FIFO input"):
            self.mocked_send(args, written=2)
        self.assertEqual(self.call("case-progress")["menu"]["steps"][0]["result"]["status"], "PARTIAL")
        with self.assertRaisesRegex(ValueError, "PARTIAL"):
            self.mocked_send(args)
        self.call("reconcile-send", "--case", "menu", "--step", "S01",
                  "--evidence", "service.log:12: menu opened")
        result = self.call("case-progress")["menu"]["steps"][0]["result"]
        self.assertEqual((result["status"], result["original_status"]), ("SENT", "PARTIAL"))

    def test_repair_limit_leaves_independent_work_available(self):
        for counter in ("environment_retry", "test_asset_adjustment"):
            value = self.read()
            value["limits"]["environment_retry_max"] = 5
            value["limits"]["test_asset_adjustment_max_rounds"] = 5
            self.write(value)
            for expected in range(1, 6):
                attempt = self.call("increment", "--counter", counter)
                self.assertTrue(attempt["allowed"])
                self.assertEqual(attempt["value"], expected)
            self.assertFalse(self.call("increment", "--counter", counter)["allowed"])
        self.action("a")
        self.assertFalse(self.read()["control"]["halt_required"])

    def test_startup_failures_can_be_analyzed_and_retried(self):
        for phase in ("STARTING", "WAITING_READY", "INTERACTING"):
            value = self.read()
            value["phase"] = phase
            self.write(value)
            self.call("transition", "--phase", "ANALYZING")
            self.call("transition", "--phase", "STARTING")

    def test_corrupt_receipt_allows_error_report_but_not_successful_cleanup(self):
        receipt, _ = self.receipt()
        receipt.write_text("{broken", encoding="utf-8")
        self.cleanup_phase()
        self.call("complete-cleanup")
        value = self.read()
        self.assertEqual((value["cleanup"]["status"], value["result_candidate"]), ("PARTIAL", "ERROR"))
        self.assertEqual(value["cleanup"]["failures"][0]["kind"], "launch_receipt")
        self.call("transition", "--phase", "REPORTING")

    def test_registration_is_idempotent_and_reused_fifo_is_retained(self):
        self.call("register-program", "--program", "a", "--pid", "101", "--start-ticks", "11",
                  "--ownership", "reused", "--command", "a")
        self.assertEqual(len(self.read()["programs"]["a"]["instances"]), 1)
        with self.assertRaisesRegex(ValueError, "retained"):
            self.call("resource", "--kind", "fifo", "--path", str(self.root / "external"), "--owner", "a")

    def test_invalid_id_and_timezone_are_reported(self):
        for bad in ("..", "../demo_20260922_120000", "demo"):
            with self.assertRaises(ValueError):
                state.safe_run_dir(self.state_root, bad)
        errors = []
        self.assertIsNone(validate_report.parse_time("2026-09-22T12:00:00", "START_TIME", errors))
        self.assertEqual(errors, ["START_TIME must include a timezone"])

    def test_recovered_pending_process_invalidates_completed_cleanup(self):
        self.cleanup_phase()
        self.call("complete-cleanup")
        receipt, _ = self.receipt()
        self.call("recover-launch", "--receipt", str(receipt))
        with self.assertRaisesRegex(ValueError, "cleanup must be completed"):
            self.call("transition", "--phase", "REPORTING")

    def test_single_cleanup_failure_cannot_skip_remaining_items(self):
        receipt, _ = self.receipt()
        self.call("recover-launch", "--receipt", str(receipt))
        self.cleanup_phase()
        self.call("mark-cleanup", "--program", "worker", "--status", "FAILED")
        with self.assertRaisesRegex(ValueError, "cleanup must be completed"):
            self.call("transition", "--phase", "REPORTING")
        with self.assertRaisesRegex(ValueError, "pending items"):
            self.call("complete-cleanup")

    def test_stop_reports_surviving_group_instead_of_success(self):
        self.call("register-program", "--program", "worker", "--pid", "201", "--start-ticks", "21",
                  "--ownership", "started_by_workflow", "--command", "worker")
        self.cleanup_phase()
        args = process_io.build_parser().parse_args([
            "stop", "--id", self.workflow_id, "--run-dir", str(self.run_dir),
            "--program", "worker", "--process-group", "--grace", "0"])
        with patch.object(process_io, "require_linux"), patch.object(process_io, "proc_info", side_effect=[
                {"alive": True, "start_ticks": 21, "process_group": 201}, {"alive": False}]), \
                patch.object(process_io.os, "killpg", create=True) as kill, \
                patch.object(process_io, "process_group_alive", return_value=True), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(process_io.command_stop(args), 2)
            kill.assert_called_once_with(201, process_io.signal.SIGTERM)

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux /proc and FIFO")
    def test_real_fifo_delivers_input_to_registered_reader(self):
        fifo = self.run_dir / "a.stdin.fifo"
        os.mkfifo(fifo, 0o600)
        fd = os.open(fifo, os.O_RDWR)
        console = self.run_dir / "reader.log"
        with console.open("wb") as log:
            child = subprocess.Popen([sys.executable, "-u", "-c", "import sys; print(sys.stdin.readline(), flush=True)"],
                                     stdin=fd, stdout=log, stderr=log)
        os.close(fd)
        try:
            value = self.read()
            instance = value["programs"]["a"]["instances"][0]
            instance.update(pid=child.pid, start_ticks=process_io.proc_info(child.pid)["start_ticks"])
            self.write(value)
            self.call("resource", "--kind", "fifo", "--path", str(fifo), "--owner", "a", "--cleanup-required", "false")
            self.action("a")
            args = process_io.build_parser().parse_args([
                "send", "--id", self.workflow_id, "--run-dir", str(self.run_dir),
                "--program", "a", "--fifo", str(fifo), "--action-id", "shared", "--text", "hello",
            ])
            with contextlib.redirect_stdout(io.StringIO()):
                process_io.command_send(args)
            child.wait(timeout=5)
            self.assertIn("hello", console.read_text())
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
