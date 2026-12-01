import unittest

from android_catalog import offers
from price_guardian import validate_product


class AndroidCaptureTests(unittest.TestCase):
    def test_additional_brands_and_current_models(self):
        lines = [
            "CELULARES NOVOS",
            "Samsung Galaxy S25 Ultra 256/12GB 5G Preto R$ 6.900",
            "Motorola Edge 60 256/12GB Azul R$ 2.850",
            "Google Pixel 9 Pro XL 512/16GB 5G Branco R$ 5.900",
            "OnePlus 13 512/16GB Verde R$ 4.900",
            "Oppo Reno 13 256/12GB 5G Prata R$ 3.200",
        ]
        rows = list(offers(lines))
        self.assertEqual(
            [(r["modelo"], r["capacidade"], r["cor"], r["preco"]) for r in rows],
            [
                ("SAMSUNG GALAXY S25 ULTRA 5G", "12/256GB", "PRETO", 6900),
                ("MOTOROLA EDGE 60", "12/256GB", "AZUL", 2850),
                ("GOOGLE PIXEL 9 PRO XL 5G", "16/512GB", "BRANCO", 5900),
                ("ONEPLUS 13", "16/512GB", "VERDE", 4900),
                ("OPPO RENO 13 5G", "12/256GB", "PRATA", 3200),
            ],
        )
        for row in rows:
            self.assertTrue(validate_product(row, log_anomalies=False)[0])

    def test_scoped_condition_price_and_variants(self):
        lines = ["APARELHOS NOVOS", "Redmi 15C 8/256 preto azul 1080",
                 "POCO C85 256/8GB (5G)", "Verde R$ 1.250",
                 "SEMINOVOS", "Samsung Galaxy A07 128GB preto R$ 600"]
        rows = list(offers(lines))
        self.assertEqual([(r["modelo"], r["capacidade"], r["cor"], r["preco"]) for r in rows],
                         [("REDMI 15C","8/256GB","PRETO",1080), ("REDMI 15C","8/256GB","AZUL",1080),
                          ("POCO C85 5G","8/256GB","VERDE",1250)])
        for row in rows:
            self.assertTrue(validate_product(row, log_anomalies=False)[0])
        self.assertFalse(validate_product(dict(rows[0],preco=999), log_anomalies=False)[0])

    def test_unknown_condition_tablets_and_used_sections(self):
        self.assertFalse(list(offers(["Realme C75 256GB preto R$ 900"])))
        self.assertFalse(list(offers(["NOVOS", "Redmi Pad 2 8/256GB preto R$ 900"])))
        self.assertFalse(list(offers(["SAMSUNG GLOBAL LACRADO","Realme C75 256GB preto R$ 900"])))
