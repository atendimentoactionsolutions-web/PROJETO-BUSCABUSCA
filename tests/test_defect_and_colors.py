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
