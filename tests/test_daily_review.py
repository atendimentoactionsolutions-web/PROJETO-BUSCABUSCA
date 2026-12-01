import tempfile
import time
import unittest
from contextlib import closing
from unittest.mock import patch
import daily_review
import painel


class ReviewCycleTests(unittest.TestCase):
    def test_weekly_observation_spans_seven_days_and_stores_only_aggregates(self):
        snapshot = {
            "whatsappStatus": "CONNECTED",
            "productsToday": 9,
            "capture": {
                "pending": 2, "failed": 0, "accepted": 8, "persisted": 7,
                "missing": 1, "held": 2, "superseded": 1, "reviewPending": 3,
                "pendingReasons": {"linha_com_preco_a_conferir": 2},
            },
            "catalog": {"issues": 1},
            "coverage": {"unmonitored": 0},
            "robots": {"capture": {"status": "ERRO", "durationSeconds": 12}},
            "conversation": "não armazenar conteúdo de conversa",
        }
        with tempfile.TemporaryDirectory() as folder:
            start = 1_800_000_000
            first = daily_review.record_weekly_observation(folder, snapshot, observed_at=start)
            self.assertEqual(first["status"], "OBSERVANDO")
            self.assertEqual(first["sampleCount"], 1)
            self.assertEqual(first["latest"]["observedAt"], time.strftime(
                "%Y-%m-%dT%H:%M:%S%z", time.localtime(start)))
            with closing(daily_review.database(folder)) as db:
                window = db.execute("SELECT inicio, fim FROM observacao_semanal WHERE id=1").fetchone()
                self.assertEqual(window[1] - window[0], daily_review.WEEKLY_OBSERVATION_SECONDS)
            later = {**snapshot, "robots": {"capture": {"status": "OK", "durationSeconds": 5}}}
            daily_review.record_weekly_observation(folder, later, observed_at=start + 3600)
            finished = daily_review.record_weekly_observation(
                folder, later, observed_at=start + daily_review.WEEKLY_OBSERVATION_SECONDS + 1)
            self.assertEqual(finished["status"], "CONCLUÍDA")
            self.assertEqual(finished["sampleCount"], 2)
            self.assertEqual(finished["totals"]["robotErrorSamples"], 1)
            with closing(daily_review.database(folder)) as db:
                stored = " ".join(str(value) for value in db.execute(
                    "SELECT robos, motivos_pendencia FROM observacao_semanal_amostras").fetchone())
            self.assertNotIn("não armazenar conteúdo de conversa", stored)
            self.assertIn("linha_com_preco_a_conferir", stored)

    def test_duplicate_deliveries_latest_price_day_and_variant(self):
        with tempfile.TemporaryDirectory() as folder:
            now = time.time()
            day = time.localtime(now)
            morning = time.mktime((*day[:3], 9, 0, 0, *day[6:]))
            def capture(ts, text):
                daily_review.save_message(folder, {"timestamp": ts, "text": text,
                                          "supplierName": "Loja", "supplierPhone": "123"})
            first = 'Mac mini M4\n512GB • 16GB — R$ 6.199\n256GB • 16GB — R$ 5.799'
            capture(morning - 86400, first)
            capture(morning, first)
            capture(morning, first)
            capture(morning + 1, 'Mac mini M4 16/512GB R$ 6.100')
            recovered = []
            result = daily_review.run(folder, painel.offer_key, lambda items: recovered.extend(items) or len(items))
            self.assertEqual(result["mensagens_relidas"], 2)
            self.assertEqual({r["capacidade"]: r["preco"] for r in recovered}, {"16/512GB": 6100, "16/256GB": 5799})

    def test_live_retry_restart_duplicates_and_new_price(self):
        with tempfile.TemporaryDirectory() as folder:
            day = time.localtime()
            morning = time.mktime((*day[:3], 9, 0, 0, *day[6:]))
            msg = {"timestamp": morning, "text": "Mac mini M4 16/512GB R$ 6.100",
                   "supplierName": "Loja", "supplierPhone": "123"}
            daily_review.save_message(folder, msg)
            with self.assertRaises(OSError):
                daily_review.run(folder, painel.offer_key, lambda _: (_ for _ in ()).throw(OSError()), live=True)
            daily_review.save_message(folder, msg)
            prices = []
            def apply(items):
                prices.extend(row["preco"] for row in items)
                return len(items)
            result = daily_review.run(folder, painel.offer_key, apply, live=True)
            self.assertEqual(result["mensagens_relidas"], 1)
            self.assertIsNone(daily_review.run(folder, painel.offer_key, apply, live=True))
            daily_review.save_message(folder, dict(msg, timestamp=morning + 2, text=msg["text"].replace("6.100", "6.050")))
            daily_review.run(folder, painel.offer_key, apply, live=True)
            self.assertEqual(prices, [6100, 6050])

    def test_removed_supplier_is_not_saved_or_replayed(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(painel, "BASE_DIR", folder), \
                patch.object(painel, "PRODUTOS_FILE", folder + "/offers.json"):
            day = time.localtime()
            timestamp = time.mktime((*day[:3], 10, 0, 0, *day[6:]))
            msg = {
                "remoteJid": "supplier-group@g.us",
                "messageId": "removed-supplier-message",
                "timestamp": timestamp,
                "text": "Mac mini M4 16/512GB PRATA R$ 6.100",
                "supplierName": "Bob Cell",
                "supplierPhone": "5511999999999",
            }
            daily_review.save_message(folder, msg)
            daily_review.block_supplier(folder, "Bob Cell", "5511999999999")

            rows = painel.parse_supplier_message(
                msg["text"], msg["supplierName"], msg["supplierPhone"],
                msg_timestamp=timestamp,
            )
            daily_review.attach_message_source(rows, msg)
            self.assertEqual(painel.upsert_parsed_products(rows), 0)
            self.assertEqual(painel.load_produtos(), [])

            report = daily_review.run(folder, painel.offer_key, painel.apply_reviewed_offers)
            self.assertEqual(report["fornecedores_bloqueados"], 1)
            self.assertEqual(report["ofertas_confirmadas"], 0)
            self.assertEqual(painel.load_produtos(), [])
            outcomes = daily_review.load_capture_outcomes(
                folder, time.strftime("%Y-%m-%d", time.localtime(timestamp))
            )
            self.assertEqual([(row["status"], row["reason"]) for row in outcomes],
                             [("held", "fornecedor_removido")])

    def test_blocked_supplier_purge_in_guardian_sweep(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(painel, "BASE_DIR", folder), \
                patch.object(painel, "PRODUTOS_FILE", folder + "/offers.json"):
            day = time.localtime()
            timestamp = time.mktime((*day[:3], 10, 41, 42, *day[6:]))
            today_str = painel.get_today_str()
            seed_item = {
                "modelo": "IPHONE DUO",
                "capacidade": "256GB",
                "cor": "NIGHT SKY",
                "categoria": "iPhones",
                "condicao": "Condição não informada",
                "preco": 14100.0,
                "fornecedor": "BOB CELL 0277",
                "telefone": "5511977770277",
                "data": today_str,
                "hora": "10:41:42",
                "mensagemOrigem": '["120363317442319205@g.us", "bob-duo"]',
                "mensagemTimestamp": timestamp,
                "mensagemEditada": False,
            }
            painel.save_produtos([seed_item])
            report = painel.perform_guardian_sweep(log_anomalies=False)
            self.assertTrue(report["changed"])
            self.assertEqual(report["removed"], 1)
            self.assertEqual(painel.load_produtos(), [])
            outcomes = daily_review.load_capture_outcomes(
                folder, time.strftime("%Y-%m-%d", time.localtime(timestamp))
            )
            self.assertEqual([(row["status"], row["reason"]) for row in outcomes],
                             [("held", "fornecedor_removido")])
            self.assertEqual(painel.upsert_parsed_products([seed_item]), 0)

    def test_noon_update_survives_delayed_delivery_and_full_review(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(painel, "PRODUTOS_FILE", folder + "/offers.json"):
            day = time.localtime()
            morning = time.mktime((*day[:3], 9, 0, 0, *day[6:]))
            for hour, price, expected in [(0, 6200, 6200), (3, 6050, 6050), (0, 6200, 6050),
                                          (4, 6300, 6300), (3, 6050, 6300)]:
                timestamp = morning + hour * 3600
                text = f"Mac mini M4 16/512GB R$ {price}"
                daily_review.save_message(folder, {"timestamp": timestamp, "text": text,
                                          "supplierName": "Loja", "supplierPhone": "123"})
                rows = painel.parse_supplier_message(text, "Loja", "123", msg_timestamp=timestamp)
                painel.upsert_parsed_products(rows)
                daily_review.run(folder, painel.offer_key, painel.apply_reviewed_offers, live=True)
                daily_review.run(folder, painel.offer_key, painel.apply_reviewed_offers)
                self.assertEqual([r["preco"] for r in painel.load_produtos()], [expected])

    def test_media_sources_are_isolated_in_capture_and_replay(self):
        day = time.localtime()
        morning = time.mktime((*day[:3], 9, 0, 0, *day[6:]))
        model = "Mac mini M4 16/512GB"
        quote = model + " R$ 6.100"
        for caption, expected in [(model, []), (quote, ["legenda"]), ("", [])]:
            with self.subTest(caption=caption), tempfile.TemporaryDirectory() as root:
                msg = dict(timestamp=morning, supplierPhone="123", supplierName="Loja",
                           text=caption, imageBase64="private-image-payload")
                identity = daily_review.save_message(root, msg)
                with patch.object(daily_review, "image_text", side_effect=AssertionError("OCR não pode executar")):
                    rows = daily_review.media_offers(root, identity, msg, painel.offer_key)
                    replay = []
                    report = daily_review.run(root, painel.offer_key, lambda items: replay.extend(items) or 0)
                self.assertEqual(rows, replay)
                self.assertEqual([r["fonteCaptura"] for r in rows], expected)
                self.assertIn(("leitura_de_imagem_desativada", "imagem"),
                              [(p[3], p[4]) for p in report["pendencias"]])
                with closing(daily_review.database(root)) as db:
                    stored = db.execute("SELECT dados FROM mensagens").fetchone()[0]
                self.assertNotIn("private-image-payload", stored)
                self.assertNotIn("imageBase64", stored)

    def test_image_ocr_is_disabled_without_running_tesseract(self):
        with tempfile.TemporaryDirectory() as folder:
            with closing(daily_review.database(folder)) as db, patch.object(
                    daily_review.subprocess, "run", side_effect=AssertionError("OCR não pode executar")):
                now = time.localtime()
                timestamp = time.mktime((*now[:3], 10, 0, 0, *now[6:]))
                text = daily_review.image_text(db, "2026-11-27", "message", "YQ==", timestamp)
        self.assertEqual(text, "")

    def test_image_only_messages_are_held_without_reading_the_image(self):
        timestamp = time.time()
        msg = {"timestamp": timestamp, "supplierPhone": "123", "supplierName": "Loja",
               "imageBase64": "image", "hasImage": True}
        with tempfile.TemporaryDirectory() as root:
            daily_review.save_message(root, msg)
            with patch.object(daily_review, "image_text", side_effect=AssertionError("OCR não pode executar")):
                report = daily_review.run(root, painel.offer_key, lambda _: 0)
            self.assertEqual(report["ofertas_confirmadas"], 0)
            self.assertIn(("leitura_de_imagem_desativada", "imagem"),
                          [(pending[3], pending[4]) for pending in report["pendencias"]])

    def test_color_siblings_with_shared_or_individual_prices(self):
        for header, variants, target, price, expected in [
            ("iPhone 12 128GB $ 1500", ["Preto", "Azul"], "Azul", 1500, 0),
            ("iPhone 17 Pro Max 512GB", ["laranja 7000", "azul 7200"], "azul 7200", 7200, 2),
            ("iPhone 17 Pro Max 512GB", ["laranja 7000", "azul 7200"], "azul 7200", 7000, None),
        ]:
            row = {"contextoOriginal": f"Novo\n{header}\n{target}", "preco": price}
            self.assertEqual(daily_review.evidence_block(row, {header: [0]}, [header, *variants]), expected)

    def test_price_evidence_must_match_the_parsed_color_variant(self):
        lines = ["IPHONE 18 PRO MAX 256GB", "GLACIER R$ 8.750", "BRGND R$ 8.750"]
        row = {"contextoOriginal": "Novo\nIPHONE 18 PRO MAX 256GB\nBRGND R$ 8.750",
               "modelo": "IPHONE 18 PRO MAX", "cor": "BURGUNDY", "preco": 8750}
        self.assertEqual(daily_review.evidence_block(row, {lines[0]: [0]}, lines), 2)
        wrong_variant = dict(row, contextoOriginal="Novo\nIPHONE 18 PRO MAX 256GB\nGLACIER R$ 8.750")
        self.assertIsNone(daily_review.evidence_block(wrong_variant, {lines[0]: [0]}, lines))

    def test_price_from_another_block_cannot_confirm_offer(self):
        row = {"contextoOriginal": "Novo\nMac mini M4\nR$ 6100", "preco": 6100}
        self.assertIsNone(daily_review.evidence_block(row, {"Mac mini M4": [0]},
                          ["Mac mini M4", "MacBook Air M4", "R$ 6100"]))

    def test_replay_does_not_replace_newer_or_unchanged_offers(self):
        row = dict(data=painel.get_today_str(), hora="12:00:00", fornecedor="X", modelo="MAC MINI M4", preco=6100)
        with patch.object(painel, "load_produtos", return_value=[row]), patch.object(painel, "upsert_parsed_products") as save:
            painel.apply_reviewed_offers([row, dict(row, hora="11:00:00", preco=7000)])
            save.assert_called_once_with([])
