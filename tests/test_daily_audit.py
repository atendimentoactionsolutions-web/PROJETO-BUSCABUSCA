import _runtime_isolation  # noqa: F401
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from scripts.daily_audit import activity_check, build_report, capture_queue_check
import painel


class DailyAuditTests(unittest.TestCase):
    def test_recent_pending_capture_is_observed_not_failed(self):
        check = capture_queue_check({
            "pending": 2,
            "failed": 0,
            "oldestPendingSeconds": 45,
        })

        self.assertEqual(check["status"], "OBSERVANDO")

    def test_stalled_or_failed_capture_queue_is_alerted(self):
        stalled = capture_queue_check({
            "pending": 1,
            "failed": 0,
            "oldestPendingSeconds": 300,
        })
        failed = capture_queue_check({
            "pending": 0,
            "failed": 1,
            "oldestPendingSeconds": 0,
        })

        self.assertEqual(stalled["status"], "ALERTA")
        self.assertEqual(failed["status"], "ALERTA")

    def test_invalid_queue_state_is_not_reported_as_clear(self):
        check = capture_queue_check({"pending": "unknown"})

        self.assertEqual(check["status"], "ERRO")

    def test_activity_check_uses_the_capture_day_business_window(self):
        timezone = ZoneInfo("America/Sao_Paulo")
        audit_time = dt.datetime(2026, 12, 2, 18, 15, tzinfo=timezone)
        last_message = dt.datetime(2026, 12, 2, 16, 30, tzinfo=timezone)

        check = activity_check(last_message.timestamp() * 1000, audit_time)

        self.assertEqual(check["status"], "ALERTA")
        self.assertIn("30 min", check["detail"])

    def test_report_escalates_to_the_most_severe_check(self):
        report = build_report(
            [
                {"name": "healthy", "status": "OK", "detail": ""},
                {"name": "pending", "status": "OBSERVANDO", "detail": ""},
                {"name": "broken", "status": "ERRO", "detail": ""},
            ],
            dt.datetime(2026, 12, 2, 18, 15, tzinfo=ZoneInfo("America/Sao_Paulo")),
        )

        self.assertEqual(report["status"], "ERRO")
        self.assertEqual(report["version"], 1)
        self.assertEqual(len(report["checks"]), 3)

    def test_panel_marks_old_daily_report_as_alert(self):
        timezone = ZoneInfo("America/Sao_Paulo")
        old_report = {
            "checkedAt": (dt.datetime.now(timezone) - dt.timedelta(hours=27)).isoformat(),
            "status": "OK",
            "summary": "fresh when created",
            "checks": [],
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.json"
            path.write_text(json.dumps(old_report), encoding="utf-8")
            with patch.object(painel, "DAILY_AUDIT_REPORT_FILE", str(path)):
                report = painel.daily_audit_report_state()

        self.assertEqual(report["status"], "ALERTA")
        self.assertEqual(report["checks"][0]["name"], "Atualidade do relatório")


if __name__ == "__main__":
    unittest.main()
