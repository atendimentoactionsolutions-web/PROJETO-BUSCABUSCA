import _runtime_isolation  # noqa: F401  (deve vir antes de painel/price_guardian)
from collections import Counter
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import daily_review
import painel
import parser_listas
import price_guardian


class SupplierCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.ts = int(time.mktime((*time.localtime()[:3], 9, 0, 0, 0, 0, -1)))

    def message(self, text, **kwargs):
        return dict(timestamp=self.ts, text=text, supplierName='Loja', supplierPhone='123',
                    remoteJid='community@g.us', messageId='original', **kwargs)

    def test_edit_replaces_original_even_when_variant_removed_and_old_delivery_retries(self):
        with tempfile.TemporaryDirectory() as root:
            original = self.message('Mac mini M4 16/512GB R$ 6100\nMac mini M4 16/256GB R$ 5000')
            edited = dict(original, text='Mac mini M4 16/512GB R$ 7100', timestamp=self.ts + 60, editKey='edit')
            daily_review.save_message(root, original)
            daily_review.save_message(root, edited)
            self.assertIsNone(daily_review.save_message(root, original))
            self.assertFalse(daily_review.source_is_current(root, daily_review.message_origin(original), self.ts))
            self.assertTrue(daily_review.source_is_current(root, daily_review.message_origin(edited), self.ts + 60, True))
            for live in (True, False):
                rows = []
                result = daily_review.run(root, painel.offer_key, lambda items: rows.extend(items) or len(items), live=live)
                self.assertEqual(result['mensagens_relidas'], 1)
                self.assertEqual([(r['capacidade'], r['preco']) for r in rows], [('16/512GB', 7100)])
                self.assertEqual(rows[0]['mensagemOrigem'], daily_review.message_origin(original))

    def test_edit_withdraws_invalid_old_offer_but_preserves_other_message(self):
        with tempfile.TemporaryDirectory() as root, patch.object(painel, "PRODUTOS_FILE", root + "/products.json"):
            msg = self.message('original')
            first = self.iphone('first', 8200)
            other = self.iphone('other', 8200)
            daily_review.attach_message_source([first], msg)
            daily_review.attach_message_source([other], dict(msg, messageId='other'))
            painel.save_produtos([first, other])
            painel.apply_supplier_message([], dict(msg, timestamp=self.ts + 60, editKey='edit'))
            self.assertEqual([r['fornecedor'] for r in painel.load_produtos()], ['other'])

    def test_full_replay_supersedes_only_replaced_condition(self):
        with tempfile.TemporaryDirectory() as root:
            item = self.iphone('supplier', 7500)
            daily_review.attach_message_source([item], self.message('lista'))
            def result(condition):
                row = dict(item, condicao=condition)
                return dict(item=row, offerKey=json.dumps(painel.offer_key(row)), status='present')
            old, new = result('Ativado'), result('Novo')
            daily_review.record_capture_outcomes(root, [old, new], full_source=True)
            daily_review.record_capture_outcomes(root, [new])
            day = time.strftime('%Y-%m-%d', time.localtime(self.ts))
            def statuses():
                return {r['item']['condicao']: r['status']
                        for r in daily_review.load_capture_outcomes(root, day)}
            self.assertEqual(statuses(), {'Ativado': 'present', 'Novo': 'present'})
            daily_review.record_capture_outcomes(root, [new], full_source=True)
            self.assertEqual(statuses(), {'Ativado': 'superseded', 'Novo': 'present'})

    def test_desktop_mac_replay_and_unparsed_price_alert(self):
        msg = self.message('iMac / M4 / 24" (24GB + 512GB)\n'
                           '10C CPU / 10C GPU (A3137) (04 saídas)\n'
                           'Silver | Azul | Verde $18.300\n'
                           'Mac mini m6 256 16RAM\nR$6650')
        def review():
            pending = []
            offers = daily_review.review_message(None, '', 'original', msg, painel.offer_key,
                                                 Counter(), pending, (set(), set()))
            return [item for item in offers.values() if item], pending
        rows, pending = review()
        self.assertEqual({(r['cor'], r['capacidade'], r['preco']) for r in rows},
                         {(c, '24/512GB', 18300) for c in ('PRATA', 'AZUL', 'VERDE')}
                         | {('PRATA', '16/256GB', 6650)})
        self.assertFalse(pending)
        with patch.object(daily_review, 'parse_supplier_message', return_value=[]):
            _, pending = review()
        self.assertEqual([p[1] for p in pending if p[3] == 'variante_mac_a_conferir'], [2, 4])

    def test_mac_subtables_reconcile_each_color_and_configuration(self):
        msg = self.message('MACBOOK AIR M5 13.6”\n16GB+512GB\n10C CPU | 8C GPU (A3449)\n'
                           'SkyBlue | Starlight $8.200\n24GB+1TB\n10C CPU | 10C GPU (A3449)\n'
                           'Silver $12.950')
        checks = []
        offers = daily_review.review_message(None, '', 'original', msg, painel.offer_key,
                                              Counter(), [], (set(), set()), checks)
        self.assertEqual([(r['capacity'], r['color'], r['price'], r['reason']) for r in checks],
                         [('16/512GB', 'AZUL', 8200, ''), ('16/512GB', 'ESTELAR', 8200, ''),
                          ('24/1TB', 'PRATA', 12950, '')])
        self.assertEqual(len([item for item in offers.values() if item]), 3)
        parsed = parser_listas.parse_supplier_message(msg['text'], 'Loja', '123', msg_timestamp=self.ts)
        with patch.object(daily_review, 'parse_supplier_message', return_value=[
                row for row in parsed if row['cor'] != 'ESTELAR']):
            checks = []
            daily_review.review_message(None, '', 'original', msg, painel.offer_key, Counter(),
                                        [], (set(), set()), checks)
        self.assertEqual([r['color'] for r in checks if r['reason']], ['ESTELAR'])

    def test_mac_ai_returns_only_lines_from_current_original(self):
        msg = self.message('MAC MINI M4\nWITH\nR$6500')
        with tempfile.TemporaryDirectory() as root, patch.object(painel, 'BASE_DIR', root):
            day, key = daily_review.save_message(root, msg)
            report = dict(dia=day, macChecks=[dict(message=key, line=3, start=1, reason='pendente')])
            (Path(root) / 'revisao_listas' / 'ultima_revisao.json').write_text(json.dumps(report))
            with patch.dict(os.environ, GEMINI_API_KEY='test'), patch.object(
                    parser_listas, 'call_gemini_api', return_value='[1,3]') as model:
                self.assertEqual(painel.mac_evidence(key, 3)['lines'], ['L1 · MAC MINI M4', 'L3 · R$6500'])
                self.assertNotIn('Loja', model.call_args.args[0])
                model.return_value = '[4]'
                with self.assertRaises(RuntimeError):
                    painel.mac_evidence(key, 3)
                daily_review.save_message(root, dict(msg, editKey='edit', timestamp=self.ts+1))
                with self.assertRaises(ValueError):
                    painel.mac_evidence(key, 3)

    def test_physical_sim_and_esim_are_not_price_peers(self):
        rows = [self.iphone(str(i), 8200, contextoOriginal='Com chip físico') for i in range(3)]
        rows.append(self.iphone('suspect', 7400, contextoOriginal='eSIM'))
        self.assertFalse(price_guardian.public_price_review(rows)[1])

    def test_edit_same_second_wins_over_original(self):
        with tempfile.TemporaryDirectory() as root:
            msg = self.message('Mac mini M4 16/512GB R$ 6100')
            daily_review.save_message(root, msg)
            daily_review.save_message(root, dict(msg, text=msg['text'].replace('6100', '7100'), editKey='edit'))
            rows = []
            daily_review.run(root, painel.offer_key, lambda items: rows.extend(items) or len(items))
            self.assertEqual([r['preco'] for r in rows], [7100])

    def test_ambiguous_edit_does_not_resurrect_original_in_review(self):
        with tempfile.TemporaryDirectory() as root:
            msg = self.message('Mac mini M4 16/512GB R$ 6100')
            daily_review.save_message(root, msg)
            daily_review.save_message(root, dict(msg, text='Preço errado. Aguarde confirmação.', timestamp=self.ts + 60, editKey='edit'))
            rows = []
            daily_review.run(root, painel.offer_key, lambda items: rows.extend(items) or len(items))
            self.assertEqual(rows, [])

    def test_ismart_multiline_macbook_is_captured_and_confirmed_in_second_read(self):
        text = """*💻MacBook Pro M6 chip*
•14 Polegadas
•16/1TB
•12-core CPU & 12-core GPU
•A3536
✅SILVER
✅BLACK
 *_R$16,750_*

*💻MacBook Pro M5 Pro chip*
•16 Polegadas
•24/1TB
•18-core CPU & 20-core GPU
•A3428
✅BLACK
*_R$19,750_*

*💻MacBook Neo*
•13 Polegadas
•8/512GB
✅SILVER *_R$5,900_*
✅BLUSH *_R$5,750_*

*_Acessórios 1ªLinha:_*
•AIRPODS PRO 2 *_R$90_*
"""
        with tempfile.TemporaryDirectory() as root:
            msg = self.message(text)
            daily_review.save_message(root, msg)
            reviewed = []
            daily_review.run(root, painel.offer_key, lambda rows: reviewed.extend(rows) or len(rows))
            m6 = [r for r in reviewed if r['modelo'] == 'MACBOOK PRO M6 14"']
            self.assertEqual({(r['capacidade'], r['cor'], r['preco']) for r in m6},
                             {('16/1TB', 'PRATA', 16750), ('16/1TB', 'PRETO ESPACIAL', 16750)})
            self.assertEqual({r['preco'] for r in reviewed if 'NEO' in r['modelo']}, {5900, 5750})
            self.assertEqual({r['capacidade'] for r in reviewed if 'M5 PRO' in r['modelo']}, {'24/1TB'})
            self.assertFalse(any('AIRPODS' in r['modelo'] for r in reviewed))
            for row in m6:
                self.assertIn('14 Polegadas\n16/1TB\n12-core CPU 12-core GPU', row['contextoOriginal'])

    def test_multiline_missing_ram_never_borrows_from_next_mac(self):
        text = 'MacBook Pro M6 chip\n14 Polegadas\n1TB\nSILVER\nR$16750\nMacBook Pro M5 chip\n14 Polegadas\n16/1TB\nBLACK\nR$13600'
        rows = parser_listas.parse_supplier_message(text, 'Loja', '123', msg_timestamp=self.ts, include_non_new=True)
        confirmed = [r for r in rows if price_guardian.validate_product(dict(r), allow_seminovo=True, log_anomalies=False)[0]]
        self.assertFalse(any('M6' in r['modelo'] for r in confirmed))
        self.assertEqual(len(confirmed), 1)

    def test_no_generative_fallback_can_invent_configuration(self):
        with patch.dict('os.environ', {'GEMINI_API_KEY': 'test'}), patch.object(parser_listas, 'call_gemini_api') as ai:
            rows = parser_listas.parse_supplier_message('MacBook informação incompleta', 'Loja', '123', msg_timestamp=self.ts)
            self.assertEqual(rows, [])
            ai.assert_not_called()

    def test_mac_ram_must_match_supplier_and_official_m6_configuration(self):
        for cap, original_cap, expected in [('16/1TB', '16/1TB', True), ('24/2TB', '24/2TB', True),
                                            ('32/4TB', '32/4TB', True), ('48/1TB', '48/1TB', False),
                                            ('16/512GB', '16/512GB', False), ('24/1TB', '16/1TB', False),
                                            ('16/1TB', '1TB', False)]:
            with self.subTest(cap=cap, original=original_cap):
                row = dict(modelo='MACBOOK PRO M6 14"', capacidade=cap, cor='PRETO',
                           preco=12000, condicao='Novo / Lacrado', categoria='MacBook & iMac',
                           contextoOriginal=f'Novo\nMacBook Pro M6 14" {original_cap} Preto R$ 12000')
                ok, reason, _ = price_guardian.validate_product(row, log_anomalies=False)
                self.assertEqual(ok, expected, reason)

    def iphone(self, supplier, price, **kwargs):
        return dict(modelo='IPHONE 17 PRO MAX', capacidade='256GB', cor='PRATA',
                    preco=price, condicao='Novo / Lacrado', categoria='iPhones',
                    fornecedor=supplier, data=painel.get_today_str(), hora='09:00:00', **kwargs)

    def test_800_and_1000_below_consensus_held_while_higher_suppliers_stay_visible(self):
        peers = [self.iphone(str(i), 8200) for i in range(3)]
        for low_price in (7200, 7400):
            with self.subTest(low_price=low_price):
                suspect = self.iphone('suspect', low_price)
                visible, held = price_guardian.public_price_review(peers + [suspect])
                self.assertEqual(len(visible), 3)
                self.assertEqual(held[0][0]['preco'], low_price)
                swept, _report = price_guardian.run_guardian_sweep(peers + [suspect], log_anomalies=False)
                self.assertEqual(len(swept), 3)
        for high_price in (9000, 9200):
            with self.subTest(high_price=high_price):
                expensive = self.iphone('expensive', high_price)
                visible, held = price_guardian.public_price_review(peers + [expensive])
                self.assertEqual(len(visible), 4)
                self.assertFalse(held)
                swept, _report = price_guardian.run_guardian_sweep(peers + [expensive], log_anomalies=False)
                self.assertEqual(len(swept), 4)

    def test_higher_priced_non_iphone_suppliers_stay_visible_in_all_categories(self):
        mac_peers = [
            dict(modelo='MACBOOK PRO M5 PRO 14"', capacidade='24/2TB', cor='PRATA',
                 preco=18800, condicao='Novo / Lacrado', categoria='MacBook & iMac',
                 fornecedor=f'Mac{i}', data=painel.get_today_str(), hora='09:00:00')
            for i in range(3)
        ]
        expensive_mac = dict(mac_peers[0], fornecedor='Bakour', preco=22200)
        visible, held = price_guardian.public_price_review(mac_peers + [expensive_mac])
        self.assertEqual(len(visible), 4)
        self.assertFalse(held)
        swept, _ = price_guardian.run_guardian_sweep(mac_peers + [expensive_mac], log_anomalies=False)
        self.assertEqual(len(swept), 4)

    def test_consensus_never_invents_seminovo_for_unknown_condition(self):
        peers = [dict(self.iphone(str(i), 8200), condicao='Condição não informada') for i in range(3)]
        suspect = dict(self.iphone('suspect', 7200), condicao='Condição não informada')
        rows, report = price_guardian.run_guardian_sweep(peers + [suspect], log_anomalies=False)
        self.assertEqual(len(rows), 3)
        self.assertEqual(report['reclassified'], 0)

    def test_legacy_inferred_seminovo_without_source_evidence_is_rejected(self):
        row = self.iphone('suspect', 9200, is_seminovo=True,
                          contextoOriginal='Condição não informada\niPhone 17 Pro Max 256GB prata R$ 9200')
        row['condicao'] = 'Seminovo'
        ok, reason, _ = price_guardian.validate_product(row, allow_seminovo=True, log_anomalies=False)
        self.assertFalse(ok)
        self.assertEqual(reason, 'CONDICAO_SEMINOVO_SEM_EVIDENCIA')

    def test_no_consensus_no_automatic_price_claim(self):
        for peers in ([8200, 8200], [7000, 8200, 9400]):
            rows = [self.iphone(str(i), price) for i, price in enumerate(peers)]
            _, held = price_guardian.public_price_review(rows + [self.iphone('suspect', 7400)])
            self.assertFalse(held)

    def test_iphone_under_800_difference_is_not_held_by_generic_percentage_rule(self):
        peers = [self.iphone(str(i), 2000) for i in range(3)]
        suspect = self.iphone('suspect', 1600)
        visible, held = price_guardian.public_price_review(peers + [suspect])
        self.assertIn(suspect, visible)
        self.assertFalse(held)

    def test_same_supplier_cannot_manufacture_consensus(self):
        rows = [self.iphone('same', 8200) for _ in range(5)] + [self.iphone('suspect', 7400)]
        self.assertFalse(price_guardian.public_price_review(rows)[1])

    def test_glacial_bordo_mac_ram_airpods_watch_ordinals_and_sim_variants(self):
        text = """LACRADOS
IPHONE 18 PRO MAX 256GB CHIP FISICO
Glacial $ R$ 9.599
Bordô R$ 9.599
IPHONE 18 PRO MAX 256GB E-SIM
Glacial $ R$ 8.550
MACBOOK AIR M5 512GB 13INCH (A3449/10C CPU/10C GPU/16GB)
MIDNIGHT R$ 8.100
Apple Ultra 3a 49mm
Black / Black Ocean Band $4.750
AirPods 4a (ANC) $1.050
AirPods Pro 3a $1.600
iPad 11a (A16) 128GB
Rosa $2.950
AirTag
(4 pack) R$ 580
"""
        with tempfile.TemporaryDirectory() as root:
            daily_review.save_message(root, self.message(text))
            reviewed = []
            daily_review.run(root, painel.offer_key, lambda rows: reviewed.extend(rows) or len(rows))
            by_mod = {}
            for r in reviewed:
                by_mod.setdefault(r['modelo'], []).append(r)
            self.assertEqual(len(by_mod.get('IPHONE 18 PRO MAX', [])), 3)
            self.assertEqual({r['cor'] for r in by_mod['IPHONE 18 PRO MAX']}, {'GLACIER', 'BURGUNDY'})
            self.assertEqual(by_mod['MACBOOK AIR M5 13"'][0]['capacidade'], '16/512GB')
            self.assertIn('APPLE WATCH ULTRA 3 49MM GPS + CELLULAR', by_mod)
            self.assertIn('AIRPODS 4 ANC', by_mod)
            self.assertIn('AIRPODS PRO 3', by_mod)
            self.assertIn('IPAD 11 A16 WI-FI', by_mod)
            self.assertIn('AIRTAG 4 PACK', by_mod)
