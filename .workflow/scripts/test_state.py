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
                "module_root": str(self.root / "modules"),
            },
            "limits": {
                "service_start_max_attempts": 2,
                "environment_retry_max": 1,
                "test_asset_adjustment_max_rounds": 2,
            }
        }), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def run_state(self, *args, error=None):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--state-root", str(self.state_root), *args],
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_version_in_cli_new_and_legacy_resume(self):
        version = (SCRIPT.resolve().parent.parent / "VERSION").read_text().strip()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        cli = subprocess.check_output([sys.executable, str(SCRIPT), "--version"], encoding="utf-8")
        self.assertEqual(cli.strip(), "fst_test_workflow " + version)
        created = self.run_state("new", "--module", "demo", "--config", str(self.config))
        self.assertEqual(created["workflow_version"], version)
        path = Path(created["run_dir"]) / "state.json"
        state = json.loads(path.read_text())
        self.assertEqual(state["workflow_version"], version)
        for previous in ("0.9.0", None):
            if previous:
                state["workflow_version"] = previous
            else:
                del state["workflow_version"]
            path.write_text(json.dumps(state))
            resume = self.run_state("resume-plan", "--id", created["test_workflow_id"])
            self.assertEqual(resume["workflow_version"], previous or "UNKNOWN")

    def test_default_and_named_suites_keep_independent_status_and_cases(self):
        root = self.root / "modules" / "condition"
        named = root / "suites" / "restart"
        named.mkdir(parents=True)
        default = root / "module.json"
        config = named / "module.json"
        base = {"module": "condition", "programs": [{"id": "svc"}], "status": "READY"}
        default.write_text(json.dumps(base))
        config.write_text(json.dumps(dict(base, status="UNVERIFIED", use_for="restart")))
        args = ("--module", "condition", "--config", str(self.config))
        items = self.run_state("suites", *args)
        self.assertEqual([i["suite"] for i in items], ["default", "restart"])
        self.assertEqual(items[1]["use_for"], "restart")
        self.run_state("new", *args, "--suite", "restart", error="UNVERIFIED")
        self.run_state("new", *args, "--suite", "../restart", error="invalid suite")
        for name, path, scope in (("default", root, "default"), ("restart", named, "acceptance")):
            created = self.run_state("new", *args, "--suite", name, "--scope", scope)
            run = ("--id", created["test_workflow_id"])
            case = path / "test.case"
            case.write_text("CASE check\nEXPECT E svc | " + name)
            if name == "restart":
                self.run_state("plan-cases", *run, "--module-config", str(default), str(case),
                               error="selected suite")
            self.run_state("plan-cases", *run, str(case))
            resume = self.run_state("resume-plan", *run)
            self.assertEqual(resume["suite"], name)
            self.assertEqual(resume["case_progress"]["check"]["steps"][0]["expected"], name)
        config.write_text(json.dumps(dict(base, status="DRAFT")))
        self.run_state("new", *args, "--suite", "restart", "--scope", "acceptance", error="DRAFT")
        config.write_text(json.dumps(dict(base, module="other")))
        self.assertIn("error", self.run_state("suites", *args)[1])
        self.run_state("new", *args, "--suite", "restart", error="does not match")
        self.assertEqual(default.read_text(), json.dumps(base))

    def test_special_requires_plan_case_and_evidence_without_onboarding(self):
        args = ("--module", "account", "--config", str(self.config))
        self.assertEqual(self.run_state("suites", *args), [])
        self.run_state("new", *args, "--special", "--scope", "acceptance", error="acceptance")
        created = self.run_state("new", *args, "--special")
        run = ("--id", created["test_workflow_id"])
        for phase in ("DISCOVERING", "PLANNING"):
            self.run_state("transition", *run, "--phase", phase)
        start = ("transition", *run, "--phase", "STARTING")
        result = ("set-result", *run, "--status", "PASS", "--business-status", "PASS", "--summary", "ok")
        self.run_state(*start, error="PLAN.md")
        self.run_state(*result, error="PLAN.md")
        Path(created["plan"]).write_text("Check rejection during outage and recovery")
        self.run_state(*start, error="plan-cases")
        config = Path(created["module_config"])
        config.write_text(json.dumps({"module": "account", "programs": [{"id": "probe"}]}))
        case = config.parent / "probe.case"
        case.write_text("CASE outage\nSEND S probe | login")
        self.run_state("plan-cases", *run, str(case), error="EXPECT")
        case.write_text("CASE outage\nEXPECT E probe | rejected during outage")
        self.run_state("plan-cases", *run, str(case))
        self.run_state(*start)
        self.run_state(*result, error="requires PASS")
        self.run_state("set-result", *run, "--status", "FAIL", "--business-status", "FAIL",
                       "--summary", "no observed failure", error="failed EXPECT")
        self.run_state("record-check", *run, "--case", "outage", "--step", "E",
                       "--status", "PASS", "--evidence", "probe.log:2 rejected")
        self.run_state(*result)
        resume = self.run_state("resume-plan", *run)
        self.assertTrue(resume["special"])
        self.assertEqual(resume["plan"], created["plan"])
        self.assertEqual(resume["scope"], "custom:special")
        self.assertFalse((self.root / "modules").exists())

    def test_special_can_close_blocked_without_starting_or_creating_assets(self):
        created = self.run_state("new", "--module", "account", "--config", str(self.config), "--special")
        run = ("--id", created["test_workflow_id"])
        self.run_state("set-result", *run, "--status", "BLOCKED", "--business-status", "NOT_RUN",
                       "--summary", "no isolated environment")
        self.run_state("transition", *run, "--phase", "CLEANING_UP")
        self.run_state("complete-cleanup", *run)
        self.assertEqual(self.run_state("resume-plan", *run)["cleanup"]["status"], "COMPLETED")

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
