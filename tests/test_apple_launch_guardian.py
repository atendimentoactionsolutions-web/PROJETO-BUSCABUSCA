import os
import tempfile
import unittest
from unittest.mock import patch

import tests._runtime_isolation  # noqa: F401
import apple_launch_guardian as alg
import apple_reference as ref
import color_guardian


SAMPLE_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Apple Newsroom</title>
    <item>
      <title>Apple introduces MacBook Pro 14- and 16-inch with M6 Pro and M6 Max</title>
      <description>The new 14-inch and 16-inch MacBook Pro models powered by M6 Pro and M6 Max arrive with PROLED display.</description>
      <link>https://www.apple.com/newsroom/2026/12/apple-introduces-macbook-pro-m6-pro-m6-max/</link>
      <pubDate>Tue, 02 Dec 2026 10:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Apple unveils iPhone 19 Air with ultra-thin titanium design</title>
      <description>Apple today announced iPhone 19 Air featuring A20 chip.</description>
      <link>https://www.apple.com/newsroom/2026/12/apple-unveils-iphone-19-air/</link>
      <pubDate>Tue, 02 Dec 2026 09:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""


class AppleLaunchGuardianTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.launches_file = os.path.join(self.tmpdir.name, "lancamentos_apple.json")
        self.audit_file = os.path.join(self.tmpdir.name, "ultima_auditoria_lancamentos.json")
        self.color_cache_file = os.path.join(self.tmpdir.name, "apple_colors_cache.json")
        self.env_patch = patch.dict(os.environ, {
            "BUSCABUSCA_APPLE_LAUNCHES_FILE": self.launches_file,
            "BUSCABUSCA_APPLE_LAUNCH_AUDIT_FILE": self.audit_file,
            "BUSCABUSCA_COLOR_CACHE_FILE": self.color_cache_file,
        })
        self.env_patch.start()

    def tearDown(self):
        self.env_patch.stop()
        self.tmpdir.cleanup()

    def test_existing_m4_pro_and_m5_proled_models_are_confirmed_immediately(self):
        self.assertTrue(ref.model_status('MACBOOK PRO M4 PRO 14"'))
        self.assertTrue(ref.model_status('MACBOOK PRO M4 PRO 16"'))
        self.assertTrue(ref.model_status('MACBOOK PRO M4 MAX 14"'))
        self.assertTrue(ref.model_status('MACBOOK PRO M5 PRO PROLED 14"'))
        self.assertTrue(ref.model_status('MACBOOK PRO M5 MAX PROLED 16"'))
        self.assertTrue(ref.model_status('APPLE TV 4K'))
        # Modelos inexistentes continuam bloqueados
        self.assertFalse(ref.model_status('MACBOOK PRO M5 13"'))
        self.assertFalse(ref.model_status('MACBOOK PRO M5 16"'))
        self.assertFalse(ref.model_status('IPHONE 19 PRO MAX'))
        self.assertFalse(ref.model_status('AIRPODS PRO 4'))

    def test_newsroom_rss_confirms_real_launch_and_unlocks_new_card(self):
        self.assertFalse(ref.model_status('IPHONE 19 AIR'))
        self.assertFalse(ref.model_status('MACBOOK PRO M6 PRO PROLED 14"'))

        pending = [
            {
                "modelo": "IPHONE 19 AIR",
                "capacidade": "256GB",
                "cor": "PRETO",
                "preco": 7900,
                "fornecedor": "Teste",
            },
            {
                "modelo": 'MACBOOK PRO M6 PRO PROLED 14"',
                "capacidade": "24/1TB",
                "cor": "PRETO ESPACIAL",
                "preco": 18500,
                "fornecedor": "Teste",
            },
            {
                "modelo": "IPHONE 19 PRO MAX",
                "capacidade": "256GB",
                "cor": "PRETO",
                "preco": 9900,
                "fornecedor": "Teste",
            },
            {
                "modelo": 'MACBOOK PRO M6 PRO PROLED 13"',
                "capacidade": "24/1TB",
                "cor": "PRETO ESPACIAL",
                "preco": 17500,
                "fornecedor": "Teste",
            },
        ]

        rss_items = alg.parse_newsroom_rss(SAMPLE_RSS)
        with patch.object(alg, "fetch_apple_newsroom_rss", return_value=rss_items), \
                patch.object(ref, "refresh", return_value=None):
            confirmed, remaining, report = alg.run_apple_launch_audit(
                pending,
                refresh_guides=True,
                fetch_rss=True,
                use_ai=False,
            )

        confirmed_models = {o["modelo"] for o in confirmed}
        remaining_models = {o["modelo"] for o in remaining}
        self.assertEqual(confirmed_models, {"IPHONE 19 AIR", 'MACBOOK PRO M6 PRO PROLED 14"'})
        self.assertEqual(remaining_models, {"IPHONE 19 PRO MAX", 'MACBOOK PRO M6 PRO PROLED 13"'})
        self.assertEqual(report["confirmedModelsCount"], 2)
        self.assertEqual(report["rejectedModelsCount"], 2)
        self.assertEqual(report["newsroomCount"], 2)

        # Uma vez confirmado pelo Radar, apple_reference.model_status passa a liberar o card!
        self.assertTrue(ref.model_status("IPHONE 19 AIR"))
        self.assertTrue(ref.model_status('MACBOOK PRO M6 PRO PROLED 14"'))
        # Modelos falsos continuam bloqueados
        self.assertFalse(ref.model_status("IPHONE 19 PRO MAX"))
        self.assertFalse(ref.model_status('MACBOOK PRO M6 PRO PROLED 13"'))

    def test_ai_verifier_confirms_with_colors_and_blocks_hallucinated_mismatch(self):
        pending = [
            {"modelo": "MAC STUDIO M6 ULTRA", "capacidade": "64/1TB", "cor": "PRATA", "preco": 29000},
            {"modelo": "AIRPODS PRO 4", "capacidade": "-", "cor": "BRANCO", "preco": 1800},
        ]

        def fake_ai(model_name, sample_offer=None):
            if "MAC STUDIO M6 ULTRA" in model_name:
                return {
                    "confirmed": True,
                    "source": "gemini_launch_verifier",
                    "canonicalName": "MAC STUDIO M6 ULTRA",
                    "officialName": "Mac Studio (M6 Ultra)",
                    "family": "MAC STUDIO",
                    "officialColors": ["Silver"],
                    "confidence": 0.96,
                    "url": "",
                    "summary": "Lançamento oficial Mac Studio M6 Ultra",
                    "reason": "confirmado_ia_oficial",
                }
            return {
                "confirmed": False,
                "source": "gemini_launch_verifier",
                "canonicalName": model_name,
                "family": "AIRPODS",
                "officialColors": [],
                "confidence": 0.1,
                "url": "",
                "summary": "Modelo não lançado",
                "reason": "rejeitado_ia_nao_oficial",
            }

        with patch.object(alg, "fetch_apple_newsroom_rss", return_value=[]), \
                patch.object(ref, "refresh", return_value=None), \
                patch.object(alg, "verify_launch_with_ai", side_effect=fake_ai):
            confirmed, remaining, report = alg.run_apple_launch_audit(
                pending, refresh_guides=False, fetch_rss=False, use_ai=True
            )

        self.assertEqual([o["modelo"] for o in confirmed], ["MAC STUDIO M6 ULTRA"])
        self.assertEqual([o["modelo"] for o in remaining], ["AIRPODS PRO 4"])
        self.assertTrue(ref.model_status("MAC STUDIO M6 ULTRA"))
        self.assertFalse(ref.model_status("AIRPODS PRO 4"))
        # Cores oficiais aprendidas também foram ensinadas ao color_guardian
        _, allowed, _ = color_guardian.lookup_official_rule("MAC STUDIO M6 ULTRA")
        self.assertIn("PRATA", allowed)

    def test_ai_consistency_guard_rejects_mismatched_official_name(self):
        # Mesmo se a IA retornasse exists=true tentando associar "MacBook Pro M5 13"" a "MacBook Pro 14-inch (M5)",
        # o guarda de consistência deve recusar!
        self.assertFalse(alg._ai_official_name_matches_candidate('MACBOOK PRO M5 13"', 'MacBook Pro 14-inch (M5)'))
        self.assertFalse(alg._ai_official_name_matches_candidate('AIRPODS PRO 4', 'AirPods 4'))
        self.assertFalse(alg._ai_official_name_matches_candidate('IPHONE 19 PRO MAX', 'iPhone 19 Pro'))
        self.assertTrue(alg._ai_official_name_matches_candidate('MACBOOK PRO M6 PRO PROLED 14"', 'MacBook Pro 14-inch PROLED (M6 Pro)'))


if __name__ == "__main__":
    unittest.main()
