import json
import os
import tempfile
import time
import unittest
from collections import Counter, defaultdict
from datetime import datetime
from unittest.mock import patch

import _runtime_isolation  # noqa: F401
import ai_line_reader
import daily_review
import parser_listas as parser
import supplier_watch
from price_guardian import validate_product


def _prep(text):
    raw = text.splitlines()
    lines = [parser.clean_line(l) for l in raw]
    positions = defaultdict(list)
    for i, line in enumerate(lines):
        positions[line].append(i)
    return raw, lines, positions


class AiLineReaderTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        patches = [
            patch.dict(os.environ, {"GEMINI_API_KEY": "teste", "BUSCABUSCA_AI_DIR": self.folder.name}),
            patch.object(ai_line_reader, "AI_ENABLED", True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        ai_line_reader._state["loaded"] = False
        self.ts = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0).timestamp()

    def read(self, text, answer, indices=None):
        raw, lines, positions = _prep(text)
        covered = set()
        unread = daily_review.unread_priced_lines(lines, covered)
        indices = indices if indices is not None else daily_review.ai_candidate_lines(lines, covered, unread)
        with patch.object(ai_line_reader, "_call", return_value=json.dumps(answer)):
            extras, ignored = ai_line_reader.read_lines("TESTE", "5511999998888", "", lines, raw, indices, self.ts)
        return raw, lines, positions, extras, ignored

    def test_apple_line_without_standard_format_is_read_and_anchored_to_original(self):
        text = "LACRADOS\nCel 15 128 Azul R$ 3.700"
        raw, lines, positions, extras, _ = self.read(
            text, [{"i": 1, "tipo": "APPLE", "produto": "IPHONE 15 128GB AZUL"}])
        self.assertEqual(len(extras), 1)
        row = extras[0][0]
        self.assertEqual((row["modelo"], row["capacidade"], row["cor"], row["preco"]),
                         ("IPHONE 15", "128GB", "AZUL", 3700.0))
        self.assertEqual(row["condicao"], "Novo / Lacrado")
        self.assertIn("Cel 15 128 Azul", row["linhaOriginal"])
        self.assertNotIn("IPHONE 15 128GB", row["linhaOriginal"])  # evidência é o texto do fornecedor
        self.assertEqual(daily_review.evidence_block(row, positions, lines, raw), 1)
        ok, reason, _ = validate_product(dict(row), allow_seminovo=True, log_anomalies=False)
        self.assertTrue(ok, reason)

    def test_price_without_currency_symbol_is_also_a_candidate(self):
        text = "LACRADOS\nIP15 128 AZUL 3700"
        raw, lines, positions, extras, _ = self.read(
            text, [{"i": 1, "tipo": "APPLE", "produto": "IPHONE 15 128GB AZUL"}])
        self.assertEqual(len(extras), 1)
        self.assertEqual(extras[0][0]["preco"], 3700.0)
        self.assertEqual(daily_review.evidence_block(extras[0][0], positions, lines, raw), 1)

    def test_invented_color_capacity_or_variant_is_rejected(self):
        text = "LACRADOS\nCel 15 128 Azul R$ 3.700"
        for product in ("IPHONE 15 128GB VERDE", "IPHONE 15 256GB AZUL", "IPHONE 15 PRO 128GB AZUL",
                        "IPHONE 16 128GB AZUL"):
            ai_line_reader._state["cache"].clear()
            _, _, _, extras, _ = self.read(text, [{"i": 1, "tipo": "APPLE", "produto": product}])
            self.assertEqual(extras, [], product)

    def test_price_always_comes_from_the_original_line(self):
        text = "LACRADOS\nCel 15 128 Azul R$ 3.700"
        _, _, _, extras, _ = self.read(text, [{"i": 1, "tipo": "APPLE", "produto": "IPHONE 15 128GB AZUL R$ 1.000"}])
        for row, _ in extras:
            self.assertEqual(row["preco"], 3700.0)

    def test_non_apple_line_is_ignored_but_apple_looking_context_is_kept_pending(self):
        raw, lines, _, extras, ignored = self.read(
            "SOMENTE ATACADO\nCAIXA JBL GO 5 R$ 235,00", [{"i": 1, "tipo": "NAO_APPLE", "produto": ""}])
        self.assertEqual((extras, ignored), ([], {1}))
        _, _, _, extras, ignored = self.read(
            "IPHONE 15 PRO\nCapa transparente R$ 35,00", [{"i": 1, "tipo": "NAO_APPLE", "produto": ""}])
        self.assertEqual((extras, ignored), ([], set()))

    def test_non_original_and_seminovo_marks_block_new_reading(self):
        _, _, _, extras, _ = self.read(
            "LACRADOS\nCel 15 128 Azul primeira linha R$ 900",
            [{"i": 1, "tipo": "APPLE", "produto": "IPHONE 15 128GB AZUL"}])
        self.assertEqual(extras, [])
        _, _, _, extras, _ = self.read(
            "LACRADOS\nCel 15 128 Azul seminovo R$ 3.000",
            [{"i": 1, "tipo": "APPLE", "produto": "IPHONE 15 128GB AZUL"}])
        for row, _ in extras:
            self.assertNotEqual(row["condicao"], "Novo / Lacrado")

    def test_cache_avoids_repeated_calls_and_unread_lines_continue_after_400(self):
        text = "LACRADOS\nCel 15 128 Azul R$ 3.700"
        raw, lines, _ = _prep(text)
        answer = [{"i": 1, "tipo": "NAO_APPLE", "produto": ""}]
        with patch.object(ai_line_reader, "_call", return_value=json.dumps(answer)) as call:
            for _ in range(3):
                ai_line_reader.read_lines("TESTE", "", "", lines, raw, [1], self.ts)
            self.assertEqual(call.call_count, 1)
        ai_line_reader._state["cache"].clear()
        ai_line_reader._state["calls"] = 400
        with patch.object(ai_line_reader, "_call", return_value="[]") as call:
            ai_line_reader.read_lines("TESTE", "", "", lines, raw, [1], self.ts)
            call.assert_called_once()
            self.assertEqual(ai_line_reader.status()["callsToday"], 401)
            self.assertIsNone(ai_line_reader.status()["callLimit"])

    def test_reads_every_offer_in_each_detected_category_and_caches_message_version(self):
        text = (
            "LACRADOS\n"
            "IPHONE 16 128GB AZUL R$ 5.000\n"
            "IPHONE 16 128GB PRETO R$ 5.100\n"
            "IPAD AIR M4 13º 128GB SPACE GRAY R$ 6.400\n"
            "IPAD AIR M4 13º 128GB STARLIGHT R$ 6.500"
        )
        raw, lines, positions = _prep(text)
        responses = {
            "iPhones": {"items": [
                {"price_line": 1, "evidence_lines": [1], "product": "IPHONE 16 128GB AZUL"},
                {"price_line": 2, "evidence_lines": [2], "product": "IPHONE 16 128GB PRETO"},
            ]},
            "iPad Pro": {"items": [
                {"price_line": 3, "evidence_lines": [3], "product": 'IPAD AIR M4 13" 128GB SPACE GRAY'},
                {"price_line": 4, "evidence_lines": [4], "product": 'IPAD AIR M4 13" 128GB STARLIGHT'},
            ]},
        }

        def category_reply(prompt):
            self.assertIn("LISTA COMPLETA", prompt)
            self.assertIn(raw[-1], prompt)
            label = next(name for name in responses if f"CATEGORIA: {name}" in prompt)
            return json.dumps(responses[label])

        with patch.object(ai_line_reader, "_call", side_effect=category_reply) as call:
            extras, failures = ai_line_reader.read_categories(
                "FONIX", "5511", "", lines, raw, self.ts, "message-version-1")
            self.assertEqual(len(extras), 4)
            self.assertEqual(failures, set())
            ai_line_reader.read_categories(
                "FONIX", "5511", "", lines, raw, self.ts, "message-version-1")
            self.assertEqual(call.call_count, 2)

        self.assertEqual(
            {(row["modelo"], row["cor"], row["preco"]) for row, _ in extras},
            {
                ("IPHONE 16", "AZUL", 5000),
                ("IPHONE 16", "PRETO", 5100),
                ('IPAD AIR M4 13" WI-FI', "CINZA ESPACIAL", 6400),
                ('IPAD AIR M4 13" WI-FI', "ESTELAR", 6500),
            },
        )
        for row, price_line in extras:
            self.assertEqual(daily_review.evidence_block(row, positions, lines, raw), price_line)
            self.assertEqual(row["linhaOriginal"], raw[price_line])
            valid, reason, _ = validate_product(dict(row), allow_seminovo=True, log_anomalies=False)
            self.assertTrue(valid, reason)

    def test_category_reader_is_used_by_the_live_message_review(self):
        text = "LACRADOS\nCel 16 128 Azul R$ 5.000"
        msg = {
            "timestamp": self.ts, "text": text, "supplierName": "FONIX",
            "supplierPhone": "5511", "groupName": "FONIX",
        }
        response = {"items": [
            {"price_line": 1, "evidence_lines": [1], "product": "IPHONE 16 128GB AZUL"}
        ]}
        offer_key = lambda row: json.dumps([
            row.get("modelo"), row.get("capacidade"), row.get("cor"), row.get("preco"), row.get("condicao")
        ])

        with patch.object(ai_line_reader, "_call", return_value=json.dumps(response)) as call:
            offers = daily_review.review_message(
                None, time.strftime("%Y-%m-%d", time.localtime(self.ts)), "live-message-version", msg, offer_key,
                Counter(), [], blocked_suppliers=(set(), set()),
            )

        self.assertEqual(call.call_count, 1)
        self.assertEqual(len(offers), 1)
        row = next(iter(offers.values()))
        self.assertEqual((row["modelo"], row["capacidade"], row["cor"], row["preco"]),
                         ("IPHONE 16", "128GB", "AZUL", 5000))
        self.assertEqual(row["linhaOriginal"], "Cel 16 128 Azul R$ 5.000")

    def test_category_reader_does_not_stop_after_six_categories(self):
        text = (
            "IPHONE 16 128GB AZUL R$ 5.000\n"
            "IPAD AIR M4 13º 128GB SPACE GRAY R$ 6.400\n"
            "MACBOOK AIR M5 13º.16/512GB ESTELAR R$ 7.900\n"
            "MAC MINI M4 16GB/256GB PRATA R$ 5.900\n"
            'IMAC M4 24" 16GB/256GB PRATA R$ 9.500\n'
            "MAC STUDIO M5 MAX 64GB/1TB PRATA R$ 18.000\n"
            "APPLE WATCH S12 46MM GPS PRETO R$ 3.200\n"
            "AIRPODS 4 ANC BRANCO R$ 1.100\n"
            "AIRTAG 4 PACK R$ 700"
        )
        raw, lines, _ = _prep(text)

        with patch.object(ai_line_reader, "_call", return_value='{"items":[]}') as call:
            extras, failures = ai_line_reader.read_categories(
                "FONIX", "5511", "", lines, raw, self.ts, "all-categories-version")

        self.assertEqual(extras, [])
        self.assertEqual(failures, set())
        self.assertEqual(call.call_count, len(ai_line_reader.CATEGORY_HINTS))
        self.assertTrue(all(raw[-1] in call.args[0] for call in call.call_args_list))

    def test_line_reader_processes_every_batch_without_a_per_review_call_cap(self):
        raw = [f"PRODUCT {index} R$ {1500 + index}" for index in range(85)]
        lines = [parser.clean_line(line) for line in raw]

        def uncertain_reply(prompt):
            items = json.loads(prompt.split("ITENS:\n", 1)[1])
            return json.dumps([{"i": item["i"], "tipo": "INCERTO", "produto": ""} for item in items])

        with patch.object(ai_line_reader, "_call", side_effect=uncertain_reply) as call:
            ai_line_reader.read_lines(
                "TESTE", "", "", lines, raw, list(range(len(lines))), self.ts)

        self.assertEqual(call.call_count, 8)

    def test_disabled_or_no_key_never_calls_ai(self):
        raw, lines, _ = _prep("LACRADOS\nCel 15 128 Azul R$ 3.700")
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}), \
                patch.object(ai_line_reader, "_call") as call:
            self.assertEqual(ai_line_reader.read_lines("T", "", "", lines, raw, [1], self.ts), ([], set()))
            call.assert_not_called()


class SupplierWatchTests(unittest.TestCase):
    def test_drop_inside_the_day_below_habitual_and_missing_supplier(self):
        with tempfile.TemporaryDirectory() as root:
            for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
                supplier_watch.record_snapshot(root, day, {"NY CELL": 100, "XFB": 80, "PEQUENO": 5})
            noon = datetime(2026, 12, 4, 13, 0)
            alerts = supplier_watch.check(root, "2026-12-04", {"NY CELL": 30, "PEQUENO": 5}, now=noon)
            kinds = {(a["supplier"], a["type"]) for a in alerts}
            self.assertIn(("NY CELL", "abaixo_do_habitual"), kinds)
            self.assertIn(("XFB", "sumiu"), kinds)
            self.assertFalse(any(a["supplier"] == "PEQUENO" for a in alerts))
            # queda dentro do próprio dia: tinha 90, ficou com 50
            supplier_watch.check(root, "2026-12-04", {"NY CELL": 90}, now=noon)
            alerts = supplier_watch.check(root, "2026-12-04", {"NY CELL": 50}, now=noon)
            self.assertIn(("NY CELL", "queda_no_dia"), {(a["supplier"], a["type"]) for a in alerts})

    def test_no_alert_in_the_morning_without_history_or_when_healthy(self):
        with tempfile.TemporaryDirectory() as root:
            early = datetime(2026, 12, 4, 8, 0)
            self.assertEqual(supplier_watch.check(root, "2026-12-04", {"NY CELL": 5}, now=early), [])
            for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
                supplier_watch.record_snapshot(root, day, {"NY CELL": 100})
            self.assertEqual(supplier_watch.check(root, "2026-12-04", {"NY CELL": 20}, now=early), [])
            late = datetime(2026, 12, 4, 15, 0)
            self.assertEqual(supplier_watch.check(root, "2026-12-04", {"NY CELL": 95}, now=late), [])


if __name__ == "__main__":
    unittest.main()
