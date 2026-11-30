import _runtime_isolation  # noqa: F401
import collections
import tempfile
import time
import unittest

import daily_review
import painel
import parser_listas


class ReviewRecoveryTests(unittest.TestCase):
    def review(self, text):
        timestamp = time.mktime((*time.localtime()[:3], 9, 0, 0, 0, 0, -1))
        msg = dict(text=text, timestamp=timestamp, supplierName='Fornecedor', supplierPhone='123')
        pending = []
        with tempfile.TemporaryDirectory() as root, daily_review.database(root) as db:
            offers = daily_review.review_message(db, time.strftime('%Y-%m-%d'), 'test', msg,
                                                painel.offer_key, collections.Counter(), pending)
        return [r for r in offers.values() if r], pending

    def test_shared_price_survives_following_colors(self):
        rows, pending = self.review('SEMINOVOS\niPhone 13 Pro Max 256GB\nR$ 2900\nPreto\nBranco\nDourado')
        self.assertEqual(len(rows), 3, pending)
        for row in rows:
            self.assertIn('R$ 2900', row['contextoOriginal'])
            self.assertEqual(row['preco'], 2900)

    def test_titanium_color_can_follow_sibling_with_header_price(self):
        rows, pending = self.review('SEMINOVOS\n16 PRO MAX 256 GB R$4,950\nTITÂNIO PRETO\nTITÂNIO DESERTO (4,999)')
        self.assertEqual({r['preco'] for r in rows}, {4950, 4999}, pending)

    def test_airtag_four_pack_does_not_inherit_later_used_section(self):
        rows, pending = self.review('AirTag d 4-700\nIPHONE VITRINE\nSwap\niPhone 16 128GB\nPreto 3450')
        tags = [r for r in rows if 'AIRTAG' in r['modelo']]
        self.assertEqual(len(tags), 1, pending)
        self.assertEqual(tags[0]['modelo'], 'AIRTAG 4 PACK')
        self.assertEqual(tags[0]['condicao'], 'Condição não informada')
        self.assertEqual(tags[0]['preco'], 700)

    def test_battery_after_price_keeps_original_order(self):
        rows, pending = self.review('SEMINOVOS\nIPHONE 16 PRO MAX 512GB E-SIM\n$(5,720)\n90%\nPRETO')
        self.assertEqual(len(rows), 1, pending)
        self.assertEqual(rows[0]['preco'], 5720)
        self.assertIn('$(5,720)\n90%', rows[0]['contextoOriginal'])

    def test_different_product_still_ends_color_evidence(self):
        rows, pending = self.review('SEMINOVOS\niPhone 13 Pro Max 256GB\nR$ 2900\nPreto\niPhone 15 128GB\nBranco')
        self.assertEqual(len(rows), 1, pending)
        self.assertEqual(rows[0]['modelo'], 'IPHONE 13 PRO MAX')

    def test_conflicting_prices_stay_held(self):
        rows, pending = self.review('SEMINOVOS\niPhone 15 128GB\nR$ 2600\nR$ 2700\nPreto\nAzul')
        self.assertFalse(rows)
        self.assertTrue(pending)
