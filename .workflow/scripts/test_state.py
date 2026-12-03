#!/usr/bin/env python3
"""Small, dependency-free regressions for the workflow state protocol."""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path


SCRIPT = Path(__file__).with_name("state.py")


class StateProtocolTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="test-workflow-state-")
        self.root = Path(self.temp.name).resolve()
        self.state_root = self.root / "state"
        self.config = self.root / "workflow.json"
        self.config.write_text(json.dumps({
            "paths": {
                "reports_root": str(self.root / "reports"),
            },
            "limits": {
                "service_start_max_attempts": 2,
                "environment_retry_max": 1,
                "test_asset_adjustment_max_rounds": 2,
            }
        }), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def run_state(self, *args):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--state-root", str(self.state_root), *args],
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_same_inode_truncation_resets_program_cursor(self):
        created = self.run_state(
            "new", "--module", "signals", "--scope", "default",
            "--config", str(self.config),
        )
        workflow_id = created["test_workflow_id"]
        for phase in ("DISCOVERING", "PLANNING", "STARTING"):
            self.run_state("transition", "--id", workflow_id, "--phase", phase)
        self.run_state(
            "register-program", "--id", workflow_id, "--program", "svc",
            "--pid", "1001", "--ownership", "reused", "--command", "svc -f",
            "--start-ticks", "11", "--log-path", "/tmp/svc.log",
        )
        self.run_state(
            "register-agent", "--id", workflow_id, "--program", "svc",
            "--agent-id", "agent-1", "--log-path", "/tmp/svc.log",
            "--log-inode", "7", "--log-offset", "0",
        )
        self.run_state(
            "event", "--id", workflow_id, "--type", "PROGRESS",
            "--program", "svc", "--agent-id", "agent-1", "--source-seq", "1",
            "--log-path", "/tmp/svc.log", "--log-inode", "7",
            "--log-offset-start", "0", "--log-offset-end", "100",
            "--summary", "first slice",
        )
        self.run_state(
            "event", "--id", workflow_id, "--type", "PROGRESS",
            "--program", "svc", "--agent-id", "agent-1", "--source-seq", "2",
            "--log-path", "/tmp/svc.log", "--log-inode", "7",
            "--log-offset-start", "0", "--log-offset-end", "10",
            "--summary", "slice after in-place truncation",
        )
        self.run_state(
            "event", "--id", workflow_id, "--type", "PROGRESS",
            "--program", "svc", "--agent-id", "agent-1", "--source-seq", "1",
            "--log-path", "/tmp/svc.log", "--log-inode", "7",
            "--log-offset-start", "0", "--log-offset-end", "90",
            "--summary", "late slice from before truncation", "--type", "READY",
        )
        state = json.loads(
            (Path(created["run_dir"]) / "state.json").read_text(encoding="utf-8")
        )
        cursor = state["agents"]["agent-1"]["programs"]["svc"]
        self.assertEqual(cursor["last_log_offset"], 10)
        self.assertEqual(state["programs"]["svc"]["last_event_type"], "PROGRESS")

    def test_v2_report_finishes_in_reports_directory(self):
        created = self.run_state(
            "new", "--module", "conditions", "--scope", "default",
            "--config", str(self.config),
        )
        workflow_id = created["test_workflow_id"]
        for phase in ("DISCOVERING", "PLANNING"):
            self.run_state("transition", "--id", workflow_id, "--phase", phase)
        self.run_state(
            "transition", "--id", workflow_id, "--phase", "WAITING_USER",
            "--message", "selftest confirmation",
        )
        waiting = self.run_state("resume-plan", "--id", workflow_id)
        self.assertEqual(waiting["resume_context"]["return_phase"], "PLANNING")
        self.run_state("transition", "--id", workflow_id, "--phase", "PLANNING")
        self.run_state(
            "set-result", "--id", workflow_id, "--status", "BLOCKED",
            "--business-status", "NOT_RUN", "--summary", "selftest blocked",
        )
        self.run_state("transition", "--id", workflow_id, "--phase", "CLEANING_UP")
        self.run_state("complete-cleanup", "--id", workflow_id)
        self.run_state("transition", "--id", workflow_id, "--phase", "REPORTING")

        run_dir = Path(created["run_dir"])
        state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
        report = Path(state["report_path"])
        self.assertEqual(report, self.root / "reports" / (workflow_id + ".md"))
        report.write_text("\n".join([
            "TEST_WORKFLOW_RESULT_V2",
            "TEST_WORKFLOW_ID: {}".format(workflow_id),
            "STATUS: BLOCKED",
            "BUSINESS_STATUS: NOT_RUN",
            "MODULE: conditions",
            "SCOPE: default",
            "CODE_REVISION: selftest",
            "START_TIME: {}".format(state["created_at"]),
            "END_TIME: {}".format(datetime.now().astimezone().isoformat(timespec="seconds")),
            "TOTAL: UNKNOWN",
            "PASSED: UNKNOWN",
            "FAILED: UNKNOWN",
            "SKIPPED: UNKNOWN",
            "SUMMARY: selftest blocked",
            "END_TEST_WORKFLOW_RESULT",
            "",
        ]), encoding="utf-8")
        self.run_state("validate-report", "--id", workflow_id)
        self.run_state("finish", "--id", workflow_id)
        completed = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
        self.assertEqual((completed["phase"], completed["status"]), ("COMPLETED", "BLOCKED"))


if __name__ == "__main__":
    unittest.main()
