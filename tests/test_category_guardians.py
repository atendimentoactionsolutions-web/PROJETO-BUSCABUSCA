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


if __name__ == "__main__":
    unittest.main()
