import unittest

from android_catalog import offers
from price_guardian import validate_product


class AndroidCaptureTests(unittest.TestCase):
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
