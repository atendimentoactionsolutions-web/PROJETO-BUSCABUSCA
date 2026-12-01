import _runtime_isolation  # noqa: F401
import os
import tempfile
import unittest

import category_guardians as cg


class CategoryGuardiansTest(unittest.TestCase):
    def test_six_dedicated_category_robots_audit_clean_and_learn(self):
        with tempfile.TemporaryDirectory() as folder:
            learn_file = os.path.join(folder, "aprendizado_categorias.json")
            rows = [
                # iPhone Novo válido
                {"modelo": "IPHONE 18 PRO MAX", "capacidade": "256GB", "cor": "GLACIER", "categoria": "iPhones", "condicao": "Novo / Lacrado", "preco": 8600, "fornecedor": "F1"},
                # iPhone Seminovo válido em duas condições (Seminovo e Ativado) -> conta unificação
                {"modelo": "IPHONE 17 PRO MAX", "capacidade": "256GB", "cor": "AZUL", "categoria": "iPhones", "condicao": "Seminovo", "preco": 6500, "fornecedor": "F1"},
                {"modelo": "IPHONE 17 PRO MAX", "capacidade": "256GB", "cor": "AZUL", "categoria": "iPhones", "condicao": "Ativado", "preco": 7500, "fornecedor": "F2"},
                # iPhone Seminovo fora da faixa (iPhone 12) -> removido pelo Robô Seminovos
                {"modelo": "IPHONE 12", "capacidade": "128GB", "cor": "PRETO", "categoria": "iPhones", "condicao": "Seminovo", "preco": 1500, "fornecedor": "F3"},
                # MacBook válido e MacBook sem RAM -> segundo removido pelo Robô MacBooks
                {"modelo": 'MACBOOK AIR M5 13"', "capacidade": "16/512GB", "cor": "MEIA-NOITE", "categoria": "Mac", "condicao": "Novo / Lacrado", "preco": 8000, "fornecedor": "F4"},
                {"modelo": 'MACBOOK AIR M5 13"', "capacidade": "512GB", "cor": "MEIA-NOITE", "categoria": "Mac", "condicao": "Novo / Lacrado", "preco": 7900, "fornecedor": "F5"},
                # iPad Mini A20 Pro 8.5" válido -> aceito pelo Robô iPad
                {"modelo": "IPAD MINI A20 PRO WI-FI", "capacidade": "128GB", "cor": "ESTELAR", "categoria": "iPad", "condicao": "Novo / Lacrado", "preco": 5600, "fornecedor": "TM"},
                # Apple Watch válido e Watch sem mm -> segundo removido pelo Robô Apple Watch
                {"modelo": "APPLE WATCH S12 42MM GPS", "capacidade": "42MM", "cor": "PRETO", "categoria": "Apple Watch", "condicao": "Novo / Lacrado", "preco": 2900, "fornecedor": "F6"},
                {"modelo": "APPLE WATCH S12 GPS", "capacidade": "-", "cor": "PRETO", "categoria": "Apple Watch", "condicao": "Novo / Lacrado", "preco": 2800, "fornecedor": "F7"},
                # AirPods válido e AirPods falso barato -> segundo removido pelo Robô AirPods/Acessórios/CPO
                {"modelo": "AIRPODS PRO 3", "capacidade": "-", "cor": "BRANCO", "categoria": "AirPods", "condicao": "Novo / Lacrado", "preco": 1450, "fornecedor": "F8"},
                {"modelo": "AIRPODS PRO 3", "capacidade": "-", "cor": "BRANCO", "categoria": "AirPods", "condicao": "Novo / Lacrado", "preco": 120, "fornecedor": "F9"},
            ]

            healed, reports, changed, removed = cg.run_category_guardians_audit(rows, learning_path=learn_file)

            self.assertTrue(changed)
            self.assertEqual(set(reports), {k for k, _ in cg.CATEGORY_ROBOT_SPECS})
            self.assertEqual(reports["cat_iphone_novos"]["validAfter"], 1)
            self.assertEqual(reports["cat_seminovos"]["validAfter"], 2)
            self.assertEqual(reports["cat_seminovos"]["removed"], 1)
            self.assertEqual(reports["cat_seminovos"]["unifiedVariants"], 1)
            self.assertEqual(reports["cat_mac"]["validAfter"], 1)
            self.assertEqual(reports["cat_mac"]["removed"], 1)
            self.assertEqual(reports["cat_ipad"]["validAfter"], 1)
            self.assertEqual(reports["cat_watch"]["validAfter"], 1)
            self.assertEqual(reports["cat_watch"]["removed"], 1)
            self.assertEqual(reports["cat_airpods_acessorios"]["validAfter"], 1)
            self.assertEqual(reports["cat_airpods_acessorios"]["removed"], 1)
            self.assertEqual(len(removed), 4)
            self.assertEqual(len(healed), 7)

            state = cg.load_learning_state(learn_file)
            self.assertEqual(state["targetDays"], 7)
            self.assertEqual(state["robots"]["cat_ipad"]["modelsLearned"]["IPAD MINI A20 PRO WI-FI | 128GB"]["minPrice"], 5600.0)
            self.assertEqual(reports["cat_seminovos"]["learning"]["trainingDay"], 1)

    def test_non_iphone_items_never_mix_into_seminovos_and_parser_resets_sections(self):
        import time
        import parser_listas as pl

        # 1. Classificação estrita de categoria (nenhum acessório/AirPods/Watch/iPad/Mac cai em cat_seminovos)
        for prod, expected_bucket in [
            ({"modelo": "APPLE PENCIL USB-C", "categoria": "Acessórios Apple", "condicao": "Ativado", "preco": 500}, "cat_airpods_acessorios"),
            ({"modelo": "MAGIC MOUSE 2", "categoria": "Acessórios Apple", "condicao": "Seminovo", "preco": 600}, "cat_airpods_acessorios"),
            ({"modelo": "AIRPODS 4 ANC", "categoria": "AirPods", "condicao": "Ativado", "preco": 900}, "cat_airpods_acessorios"),
            ({"modelo": "APPLE WATCH S12 42MM GPS", "categoria": "Apple Watch", "condicao": "Seminovo", "preco": 2650}, "cat_watch"),
            ({"modelo": 'IPAD AIR M4 13" WI-FI', "categoria": "iPad", "condicao": "Deslacrado", "preco": 5900}, "cat_ipad"),
            ({"modelo": 'MACBOOK AIR M5 13"', "categoria": "MacBook & iMac", "condicao": "Ativado", "preco": 7950}, "cat_mac"),
            ({"modelo": "IPHONE 15", "categoria": "iPhones", "condicao": "Seminovo", "preco": 2650}, "cat_seminovos"),
        ]:
            self.assertEqual(cg.classify_robot_bucket(prod), expected_bucket, prod)

        # 2. Parser não vaza "NUNCA FOI ATIVADO" nem "MacBook Semi Novo" para Watch/Acessórios seguintes
        noon_ts = time.mktime(time.localtime()[:3] + (12, 0, 0, 0, 0, -1))
        msg = (
            "📱 Tabela de iPhone Lacrado\n"
            "💻 Lista de MacBook Semi Novo\n"
            "MacBook Air M1 13\" 8/256GB Space Gray R$ 3.850\n"
            "⌚️ Lista de Apple Watch\n"
            "Apple Watch S12 42mm GPS Preto R$ 2.650\n"
            "🖱️ Tabela de Acessorios\n"
            "Apple Pencil USB-C R$ 550\n"
            "Magic Mouse 2 Branco R$ 600\n"
            "Acessórios APPLE JÁ VEM ATIVADOS\n"
            "Apple Pencil Pro R$ 850\n"
        )
        rows = pl.parse_supplier_message(msg, "Fornecedor Teste", "5511999990000", msg_timestamp=noon_ts, include_non_new=True)
        by_mod = {r["modelo"]: r for r in rows}
        self.assertEqual(by_mod['MACBOOK AIR M1 13"']["condicao"], "Seminovo")
        self.assertEqual(by_mod["APPLE WATCH S12 42MM GPS"]["condicao"], "Novo / Lacrado")
        self.assertEqual(by_mod["APPLE PENCIL USB-C"]["condicao"], "Novo / Lacrado")
        self.assertEqual(by_mod["MAGIC MOUSE 2"]["condicao"], "Novo / Lacrado")
        self.assertEqual(by_mod["APPLE PENCIL PRO"]["condicao"], "Novo / Lacrado")


if __name__ == "__main__":
    unittest.main()
