import _runtime_isolation  # noqa: F401
import time
import unittest
from unittest.mock import patch

import painel


class CoverageGroupsTest(unittest.TestCase):
    def test_slow_whatsapp_reuses_recent_group_list(self):
        groups = [{"id": "1@g.us", "subject": "Fornecedor"}]
        with patch.dict(painel._panel_groups_cache, {"at": time.time() - 120, "groups": groups}), \
                patch.object(painel, "panel_groups_snapshot", return_value=(groups, "x", "TimeoutError: timed out")):
            result = painel.coverage_bridge_get("/api/groups")
        self.assertTrue(result["ok"])
        self.assertEqual(result["groups"], groups)

    def test_old_group_list_is_still_reported_as_failure(self):
        groups = [{"id": "1@g.us"}]
        with patch.dict(painel._panel_groups_cache, {"at": time.time() - 3600, "groups": groups}), \
                patch.object(painel, "panel_groups_snapshot", return_value=(groups, "x", "TimeoutError: timed out")):
            with self.assertRaises(TimeoutError):
                painel.coverage_bridge_get("/api/groups")

    def test_empty_group_list_never_counts_as_coverage(self):
        with patch.dict(painel._panel_groups_cache, {"at": 0.0, "groups": []}), \
                patch.object(painel, "panel_groups_snapshot", return_value=([], None, "HTTPError 500")):
            with self.assertRaises(TimeoutError):
                painel.coverage_bridge_get("/api/groups")


class PendingReasonsTest(unittest.TestCase):
    def test_reasons_count_each_message_once_per_reason(self):
        rows = [
            ["m1", 3, "", "linha_com_preco_a_conferir", "lista"],
            ["m1", 7, "", "linha_com_preco_a_conferir", "lista"],
            ["m2", None, "", "leitura_de_imagem_desativada", "imagem"],
            ["m3", 1, "IPHONE", "linha_com_preco_a_conferir", "lista"],
        ]
        self.assertEqual(
            painel.pending_reason_counts(rows),
            [("linha_com_preco_a_conferir", 2), ("leitura_de_imagem_desativada", 1)],
        )


if __name__ == "__main__":
    unittest.main()
