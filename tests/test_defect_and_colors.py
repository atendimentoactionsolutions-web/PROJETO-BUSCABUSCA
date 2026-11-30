import _runtime_isolation  # noqa: F401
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
    return parser.parse_supplier_message(
        text, "TESTE", "5511999999999", "grupo",
        msg_timestamp=1796040000, include_non_new=True,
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


if __name__ == "__main__":
    unittest.main()
