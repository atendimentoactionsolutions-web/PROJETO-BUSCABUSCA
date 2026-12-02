import _runtime_isolation  # noqa: F401
import time
import unittest

import parser_listas as parser
from price_guardian import validate_product

# Formato real da Ultra Phone (30/11/2026): a lista inteira é de aparelhos com peça não genuína.
DEFECT_LIST = """🔥*SUPER PROMOÇÃO*🔥

*📍Galeria ORIENTAL (LOJA 73A)*
*📌BATERIA 85% A CIMA*

*APARELHOS COM PEÇA NÃO GENUÍNA/DESCONHECIDA*

*💥FACE ID INDISPONÍVEL*
*📱13 128 GB R$1,350*
⚫️PRETO
*📱16 PRO MAX 256 GB R$3,699*
⚫️TITÂNIO PRETO
*💥TELA NÃO GENUÍNA/DESCONHECIDA*
*📱15 PLUS 256 GB R$2,199*
🟡AMARELO"""


def parse(text):
    today = time.localtime()
    ts = int(time.mktime((*today[:3], 10, 0, 0, *today[6:])))
    return parser.parse_supplier_message(
        text, "TESTE", "5511999999999", "grupo",
        msg_timestamp=ts, include_non_new=True,
    )


class DefectiveDevicesTest(unittest.TestCase):
    def test_list_of_devices_with_unknown_parts_is_discarded(self):
        self.assertEqual(parse(DEFECT_LIST), [])

    def test_guardian_blocks_defect_mentions_in_original_line(self):
        for line in (
            "IPHONE 15 PLUS 256GB AMARELO R$ 2.199 TELA NÃO GENUÍNA",
            "IPHONE 13 128GB PRETO R$ 1.350 FACE ID INDISPONÍVEL",
            "IPHONE 14 128GB AZUL R$ 1.900 PEÇA DESCONHECIDA",
        ):
            ok, reason, _ = validate_product({
                "modelo": "IPHONE 15 PLUS", "capacidade": "256GB", "cor": "AMARELO",
                "preco": 2199, "condicao": "Seminovo", "linhaOriginal": line,
            }, allow_seminovo=True, log_anomalies=False)
            self.assertFalse(ok, line)
            self.assertIn("NAO_ORIGINAL_BLOQUEADO", reason)

    def test_genuine_message_and_normal_seminovo_still_pass(self):
        rows = parse("SEMINOVOS 🔋 90%+\n📱 iPhone 15 128GB\n🖤 Preto — R$ 2.650")
        self.assertEqual([(r["modelo"], r["cor"], r["preco"]) for r in rows],
                         [("IPHONE 15", "PRETO", 2650.0)])

    def test_avarias_com_mensagem_com_detalhes_grade_b_and_invalid_storage_are_blocked(self):
        # Caso real Infinity Mobile (02/12/2026): seção inteira de avarias e mensagens descartada
        avaria_msg = (
            "📱 IPHONES COM AVARIAS E MENSAGENS 🚨\n"
            "📱 iPhone 13 Pro Max 256gb — R$ 2.150 🖤\n"
            "📱 iPhone 16 Plus 128GB — R$ 2.950 🖤\n"
        )
        self.assertEqual(parse(avaria_msg), [])

        # Caso real NV Cell / Lumix / Troy Cell (com mensagem, com detalhes, GRADE B)
        for line in (
            "IPHONE 16 PRO MAX 256GB (BRANCO) - R$ 4.600,00 (com mensagem)",
            "IPHONE 14 PLUS 128GB (AZUL) - R$ 1.700 com detalhes",
            "IPHONE 14 PRO MAX 128GB (ROXO) - R$ 2.980 GRADE B",
        ):
            ok, reason, _ = validate_product({
                "modelo": "IPHONE 14 PLUS", "capacidade": "128GB", "cor": "AZUL",
                "preco": 1700, "condicao": "Seminovo", "linhaOriginal": line,
            }, allow_seminovo=True, log_anomalies=False)
            self.assertFalse(ok, line)
            self.assertIn("NAO_ORIGINAL_BLOQUEADO", reason)

        # Capacidade inexistente: iPhone 16 Pro Max 128GB nunca existiu (começa em 256GB)
        ok_cap, reason_cap, _ = validate_product({
            "modelo": "IPHONE 16 PRO MAX", "capacidade": "128GB", "cor": "PRETO",
            "preco": 5100, "condicao": "Seminovo",
        }, allow_seminovo=True, log_anomalies=False)
        self.assertFalse(ok_cap)
        self.assertIn("CAPACIDADE_INEXISTENTE", reason_cap)

        # Typo "Airpods 4 AMC" deve ser lido como AIRPODS 4 ANC
        self.assertEqual(parser.canonicalize_apple_model("AIRPODS 4 AMC"), "AIRPODS 4 ANC")

        # Não-iPhones usados/open box/ativados são removidos pelo robô da categoria para não duplicar abas de Novos
        import category_guardians as cg
        healed, reports, _, removed = cg.run_category_guardians_audit([
            {"modelo": 'IPAD AIR M4 13" WI-FI', "capacidade": "128GB", "cor": "CINZA ESPACIAL", "preco": 5900, "condicao": "Deslacrado", "categoria": "iPad", "fornecedor": "F1"},
            {"modelo": 'IPAD AIR M4 13" WI-FI', "capacidade": "128GB", "cor": "ROXO", "preco": 6500, "condicao": "Novo / Lacrado", "categoria": "iPad", "fornecedor": "F1"},
        ])
        self.assertEqual(len(healed), 1)
        self.assertEqual(healed[0]["preco"], 6500)
        self.assertEqual(reports["cat_ipad"]["removed"], 1)

    def test_macbook_pro_proled_variants_parse_and_validate_separately(self):
        msg = (
            "LACRADOS\n"
            "* 💻 MACBOOK PRO PROLED XDR DISPLAY M5 PRO 14”\n"
            "* ⚙️ 24GB RAM | 1TB SSD\n"
            "* ⬛️SPACE BLACK R$21.900.00\n"
            "✨ MACBOOK PRO M5 PRO 16” PROLED\n"
            "🔹 1TB • 24GB\n"
            "Silver — R$ 27.100,00\n"
            "💻*MacBook PRO, M5 MAX, PROLED XDR 16” 36G 2TB*\n"
            "💵*(43,000)*\n"
            "✅Silver\n"
            "💻*MacBook PRO, M5 PRO, PROLED XDR 14” 48G 1TB*\n"
            "💵*(32,000)*\n"
            "✅Black\n"
            "✅ MAC PRO M5 PRO LED T14 24 RAM 1TB\n"
            "PRETO 💰 R$ 21.950,00\n"
            "💻MACBOOK PRO M5 PROLED XDR [1TB/24] (14)\n"
            "🪙{24.500.00} SILVER\n"
        )
        rows = parse(msg)
        validated = []
        for row in rows:
            ok, reason, cleaned = validate_product(dict(row), allow_seminovo=True, log_anomalies=False)
            self.assertTrue(ok, f"{row} -> {reason}")
            validated.append((cleaned["modelo"], cleaned["capacidade"], cleaned["cor"], cleaned["preco"]))
        self.assertEqual(validated, [
            ('MACBOOK PRO M5 PRO PROLED 14"', "24/1TB", "PRETO ESPACIAL", 21900.0),
            ('MACBOOK PRO M5 PRO PROLED 16"', "24/1TB", "PRATA", 27100.0),
            ('MACBOOK PRO M5 MAX PROLED 16"', "36/2TB", "PRATA", 43000.0),
            ('MACBOOK PRO M5 PRO PROLED 14"', "48/1TB", "PRETO ESPACIAL", 32000.0),
            ('MACBOOK PRO M5 PRO PROLED 14"', "24/1TB", "PRETO ESPACIAL", 21950.0),
            ('MACBOOK PRO M5 PRO PROLED 14"', "24/1TB", "PRATA", 24500.0),
        ])


class IPhone17ColorNamesTest(unittest.TestCase):
    def test_sage_and_mist_blue_use_official_palette(self):
        rows = parse("🔹 IPHONE 17 — 256GB\n🌿 Sage — R$ 5.250\n🔵 Mist Blue — R$ 5.260")
        found = {(r["cor"], r["preco"]) for r in rows}
        self.assertEqual(found, {("VERDE", 5250.0), ("AZUL", 5260.0)})
        for row in rows:
            ok, reason, _ = validate_product(dict(row), allow_seminovo=True, log_anomalies=False)
            self.assertTrue(ok, reason)


class HsoAsisSeminovoTest(unittest.TestCase):
    def test_zoi_cell_hso_and_asis_are_seminovos_within_allowed_range(self):
        text = """📱 IPHONES ZOI CELL
 18 PRO MAX — 512GB (HSO)🇺🇸
*(COM GARANTIA APPLE)*
▫️BURGUNDY —💲10.100,00
 17 PRO MAX — 256GB (HSO)🇺🇸
*(COM GARANTIA APPLE)*
▫️AZUL —💲7.100,00
 17 — 256GB (HSO)🇺🇸
*(COM GARANTIA ATE 23 DE AGOSTO 2027)*
▫️LAVANDER —💲4.850,00
 17 PRO MAX — 512GB (ASIS)🇺🇸
▫️LARANJA —💲7.400,00"""
        accepted = []
        for row in parse(text):
            ok, reason, item = validate_product(dict(row), allow_seminovo=True, log_anomalies=False)
            if ok:
                accepted.append((item["modelo"], item["capacidade"], item["cor"], item["preco"]))
                self.assertTrue(price_guardian_is_seminovo(item), item)
        self.assertEqual(sorted(accepted), sorted([
            ("IPHONE 17 PRO MAX", "256GB", "AZUL", 7100.0),
            ("IPHONE 17", "256GB", "LAVANDA", 4850.0),
            ("IPHONE 17 PRO MAX", "512GB", "LARANJA", 7400.0),
        ]))


def price_guardian_is_seminovo(item):
    import price_guardian
    return price_guardian._is_seminovo_condition(item.get("condicao"), item.get("categoria", ""))


if __name__ == "__main__":
    unittest.main()
