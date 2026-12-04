import _runtime_isolation  # noqa: F401  (deve vir antes de painel/price_guardian)
import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import access_control
import painel

SENSITIVE = ("fornecedor", "telefone", "origem", "linhaOriginal", "mensagemOrigem", "cost", "custo", "F1-SECRETO", "5511999990001")


class StorePricingTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.prod_file = os.path.join(self.folder.name, "produtos_dia.json")
        self.patches = [
            patch.dict(os.environ, {"OFORNECEDOR_DB_DIR": os.path.join(self.folder.name, "db")}),
            patch.object(access_control, "LEGACY_ACCOUNTS_FILE", os.path.join(self.folder.name, "none.json")),
            patch.object(access_control, "LEGACY_SECRET_FILE", os.path.join(self.folder.name, "none.txt")),
            patch.object(access_control, "_secret_cache", None),
            patch.object(painel, "PRODUTOS_FILE", self.prod_file),
            patch.object(painel, "bridge_status_lite", return_value={"status": "CONNECTED", "communitiesCount": 1}),
        ]
        for p in self.patches:
            p.start()
        painel._showcase_cache.clear()
        access_control.init_db()
        access_control.create_account("joao", "senha1", name="Loja do João", expires_at="2099-12-31")
        access_control.create_account("maria", "senha2", name="Maria Cell", expires_at="2099-12-31")

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.folder.cleanup()

    def test_name_change_preserves_margin_and_fees(self):
        saved = access_control.save_store_settings("joao", {
            "rules": {"default": {"type": "fixed", "value": 175}},
            "fees": {"debit": {"rate": 2.5, "on": True}},
        })
        renamed = access_control.save_store_settings("joao", {"storeName": "Loja nova"})
        self.assertEqual(renamed["rules"], saved["rules"])
        self.assertEqual(renamed["fees"], saved["fees"])

    def test_public_store_does_not_require_store_name(self):
        saved = access_control.save_store_settings("joao", {
            "slug": "loja-simples",
            "publicEnabled": True,
        })
        self.assertTrue(saved["publicEnabled"])
        self.assertEqual(saved["slug"], "loja-simples")

    def test_catalog_limit_is_independent_and_expires(self):
        with patch.object(painel, "_catalog_reads", {}), patch.object(painel.time, "monotonic", return_value=120) as clock:
            for _ in range(60):
                self.assertTrue(painel.allow_catalog_read(("account", "joao")))
            self.assertFalse(painel.allow_catalog_read(("account", "joao")))
            self.assertTrue(painel.allow_catalog_read(("account", "maria")))
            clock.return_value = 180
            self.assertTrue(painel.allow_catalog_read(("account", "joao")))

    def test_rules_are_validated_and_isolated_per_store(self):
        saved = access_control.save_store_settings("joao", {
            "storeName": "Loja do João", "slug": "Loja do João!", "publicEnabled": True,
            "rules": {
                "default": {"type": "percent", "value": 10},
                "categories": {"iphone": {"type": "fixed", "value": 350}, "naoexiste": {"type": "fixed", "value": 9},
                               "mac": {"type": "percent", "value": -5}},
                "models": {"iPhone 17 Pro Max": {"type": "fixed", "value": 500}},
            },
        })
        self.assertEqual(saved["slug"], "loja-do-joao")
        self.assertEqual(saved["rules"]["categories"], {"iphone": {"type": "fixed", "value": 350.0}})
        self.assertEqual(saved["rules"]["models"], {"iphone 17 pro max": {"type": "fixed", "value": 500.0}})
        self.assertEqual(access_control.get_store_settings("maria")["rules"]["default"], {"type": "percent", "value": 0})
        with self.assertRaises(ValueError):
            access_control.save_store_settings("maria", {"storeName": "Outra", "slug": "loja-do-joao", "publicEnabled": True})
        with self.assertRaises(ValueError):
            access_control.save_store_settings("maria", {"slug": "", "publicEnabled": True})

    def test_name_rules_and_seminovo_reference_are_saved_in_order(self):
        saved = access_control.save_store_settings("joao", {"rules": {
            "patterns": [{"match": "iPhone 18", "type": "fixed", "value": 1300},
                         {"match": "macbook  MAX", "type": "fixed", "value": 2500},
                         {"match": "", "type": "fixed", "value": 9}, {"match": "x", "type": "fixed", "value": -1}],
            "seminovoReference": "trimmed"}})
        self.assertEqual(saved["rules"]["patterns"], [
            {"match": "iphone 18", "type": "fixed", "value": 1300.0},
            {"match": "macbook max", "type": "fixed", "value": 2500.0}])
        self.assertEqual(saved["rules"]["seminovoReference"], "trimmed")
        self.assertEqual(access_control.save_store_settings("joao", {"rules": {"seminovoReference": "x"}})["rules"]["seminovoReference"], "min")

    def test_store_settings_survive_restart_and_are_removed_with_account(self):
        access_control.save_store_settings("joao", {"storeName": "João", "slug": "joao", "rules": {"default": {"type": "percent", "value": 12}}})
        access_control.init_db()
        self.assertEqual(access_control.get_store_settings("joao")["rules"]["default"]["value"], 12.0)
        access_control.delete_account("joao")
        self.assertEqual(access_control.get_store_settings("joao")["slug"], "")

    def test_every_user_keeps_own_fees_and_margins_across_restarts(self):
        for user, pct in (("cledson", 7), ("admin", 9), ("joao", 11)):
            access_control.save_store_settings(user, {
                "rules": {"default": {"type": "percent", "value": pct}},
                "fees": {"debit": 1.5, "credit": {"1": 3.2, "12": {"rate": 15.9, "on": False}, "21": {"rate": 22.5, "on": True}, "22": 4, "2": 99}},
            })
        access_control.init_db()  # novo deploy / reinício
        for user, pct in (("cledson", 7), ("admin", 9), ("joao", 11)):
            st = access_control.get_store_settings(user)
            self.assertEqual(st["rules"]["default"]["value"], float(pct))
            self.assertEqual(st["fees"], {"debit": {"rate": 1.5, "on": True}, "credit": {
                "1": {"rate": 3.2, "on": True}, "12": {"rate": 15.9, "on": False}, "21": {"rate": 22.5, "on": True}}})
        # Desligado continua guardado, mas não vai para o público
        self.assertEqual(access_control.active_store_fees(access_control.get_store_settings("joao")["fees"])["credit"],
                         {"1": {"rate": 3.2, "on": True}, "21": {"rate": 22.5, "on": True}})
        # Salvar só as margens nunca apaga as taxas já gravadas
        access_control.save_store_settings("joao", {"rules": {"default": {"type": "fixed", "value": 200}}})
        self.assertEqual(access_control.get_store_settings("joao")["fees"]["credit"]["12"], {"rate": 15.9, "on": False})

    def test_old_store_table_is_migrated_without_losing_margins(self):
        import sqlite3
        conn = sqlite3.connect(access_control.get_db_path())
        conn.execute("DROP TABLE store_settings")
        conn.execute("""CREATE TABLE store_settings (username TEXT PRIMARY KEY, store_name TEXT NOT NULL DEFAULT '',
                        slug TEXT UNIQUE, public_enabled INTEGER NOT NULL DEFAULT 0,
                        rules_json TEXT NOT NULL DEFAULT '{}', updated_at TEXT NOT NULL)""")
        conn.execute("INSERT INTO store_settings VALUES ('joao','João','joao',1,'{\"default\":{\"type\":\"percent\",\"value\":13}}','2026-11-30')")
        conn.commit()
        conn.close()
        access_control.init_db()
        st = access_control.get_store_settings("joao")
        self.assertEqual(st["rules"]["default"]["value"], 13.0)
        self.assertEqual(st["slug"], "joao")
        self.assertEqual(st["fees"], {"debit": None, "credit": {}})

    def test_store_logo_png_only_persists_and_is_backed_up(self):
        import base64, struct, zlib, glob
        def png(w, h):
            raw = b"".join(b"\x00" + b"\x00\x00\x00\x00" * w for _ in range(h))
            chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
            return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
        logo = png(40, 20)
        st = access_control.save_store_logo("joao", "data:image/png;base64," + base64.b64encode(logo).decode())
        self.assertTrue(st["hasLogo"])
        access_control.save_store_settings("joao", {"rules": {"default": {"type": "percent", "value": 5}}})
        access_control.init_db()
        self.assertEqual(access_control.get_store_logo("joao"), logo)
        self.assertTrue(access_control.get_store_settings("joao")["hasLogo"])
        for bad in ("data:image/jpeg;base64,AAAA", "naoebase64!!", base64.b64encode(b"GIF89a....").decode(),
                    base64.b64encode(png(2000, 10)).decode()):
            with self.assertRaises(ValueError):
                access_control.save_store_logo("joao", bad)
        backups = sorted(glob.glob(os.path.join(access_control.get_backups_dir(), "accounts_*.json")))
        data = json.load(open(backups[-1], encoding="utf-8"))
        self.assertTrue(any(item.get("logo_png") for item in data["stores"]))
        self.assertFalse(access_control.delete_store_logo("joao")["hasLogo"])

    def test_store_features_are_admin_only(self):
        self.assertTrue(access_control.can_use_store_features("admin"))
        self.assertFalse(access_control.can_use_store_features("cledson"))
        self.assertFalse(access_control.can_use_store_features("joao"))
        self.assertFalse(access_control.can_use_store_features("maria"))

    def test_public_store_only_for_enabled_active_accounts(self):
        access_control.save_store_settings("joao", {"storeName": "João", "slug": "joao", "publicEnabled": False})
        self.assertEqual(access_control.find_public_store("joao"), (None, None))
        access_control.save_store_settings("joao", {"storeName": "João", "slug": "joao", "publicEnabled": True})
        self.assertEqual(access_control.find_public_store("joao"), (None, None))
        access_control.save_store_settings("admin", {"storeName": "Admin", "slug": "admin", "publicEnabled": True})
        self.assertIsNotNone(access_control.find_public_store("admin")[0])
        access_control.set_account_active("admin", False)
        self.assertEqual(access_control.find_public_store("admin"), (None, None))

    @unittest.skipUnless(shutil.which("node") or os.path.exists(str(painel.NODE_EXE)), "Node.js necessário")
    def test_admin_iphone_18_pro_max_black_uses_captured_cost_plus_margin(self):
        today = painel.get_today_str()
        painel.save_produtos([
            dict(modelo="IPHONE 18 PRO MAX", categoria="iPhones", capacidade="256GB", cor="PRETO",
                 preco=8450, condicao="Novo / Lacrado", fornecedor="F1-SECRETO", data=today, hora="10:00:00"),
        ])
        settings = access_control.save_store_settings("admin", {
            "storeName": "Loja Admin", "slug": "admin", "publicEnabled": True,
            "rules": {"models": {"iPhone 18 Pro Max": {"type": "fixed", "value": 1300}}},
        })
        self.assertNotIn("fixedPrices", settings)

        server = ThreadingHTTPServer(("127.0.0.1", 0), painel.PanelHandler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            conn.request("GET", "/api/loja/admin", headers={"Host": "ofornecedor.tech", "X-Forwarded-For": "203.0.113.9"})
            response = conn.getresponse()
            data = json.loads(response.read().decode("utf-8"))
            conn.close()
            self.assertEqual(response.status, 200, data)
            self.assertEqual(data["groups"][0]["variants"][0]["minimum"], 9850.0)
        finally:
            server.shutdown()
            server.server_close()

    @unittest.skipUnless(shutil.which("node") or os.path.exists(str(painel.NODE_EXE)), "Node.js necessário")
    def test_http_showcase_applies_margins_and_never_leaks_cost_or_suppliers(self):
        today = painel.get_today_str()
        base = dict(categoria="iPhones", capacidade="256GB", condicao="Novo / Lacrado", fornecedor="F1-SECRETO",
                    telefone="5511999990001", origem="grupo", linhaOriginal="17 PRO MAX 256 LARANJA 7500",
                    data=today, hora="10:00:00")
        painel.save_produtos([
            dict(base, modelo="IPHONE 17 PRO MAX", cor="LARANJA", preco=7500),
            dict(base, modelo="IPHONE 17 PRO MAX", cor="LARANJA", preco=7800, fornecedor="F2"),
            dict(base, modelo="IPHONE 17", cor="PRETO", preco=5000),
        ])
        access_control.save_store_settings("admin", {
            "storeName": "Loja do João", "slug": "admin", "publicEnabled": True,
            "rules": {"default": {"type": "percent", "value": 10},
                      "categories": {"iphone": {"type": "fixed", "value": 300}},
                      "models": {"IPHONE 17 PRO MAX": {"type": "percent", "value": 5}}},
            "fees": {"credit": {"10": 10, "18": {"rate": 20, "on": False}}},
        })
        server = ThreadingHTTPServer(("127.0.0.1", 0), painel.PanelHandler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        ext = {"Host": "ofornecedor.tech", "X-Forwarded-For": "203.0.113.9"}

        def get(path, headers=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            conn.request("GET", path, headers=headers or ext)
            resp = conn.getresponse()
            body = resp.read().decode("utf-8")
            conn.close()
            return resp.status, body

        try:
            status, html = get("/loja/admin")
            self.assertEqual(status, 200)
            self.assertIn("/loja.js", html)
            status, raw = get("/api/loja/admin")
            self.assertEqual(status, 200, raw)
            data = json.loads(raw)
            prices = {g["model"]: [v["minimum"] for v in g["variants"]] for g in data["groups"]}
            self.assertEqual(prices["iPhone 17 Pro Max"], [7980.0])   # custo admin já inclui DFU (+R$ 100) + margem modelo de 5%
            self.assertEqual(prices["iPhone 17"], [5400.0])              # custo admin já inclui DFU (+R$ 100) + margem iPhone de R$ 300
            self.assertEqual(data["storeName"], "Loja do João")
            cards = {g["model"]: g["variants"][0]["card"] for g in data["groups"]}
            self.assertEqual(cards["iPhone 17"], {"n": 10, "each": 600.0, "total": 6000.0})  # 5400 / taxa ativa 90%: 6000 total
            self.assertEqual(data["fees"], {"debit": None, "credit": {"10": {"rate": 10.0, "on": True}}})
            self.assertFalse(data["hasLogo"])
            self.assertEqual(get("/loja/admin/logo.png")[0], 404)
            for word in SENSITIVE:
                self.assertNotIn(word, raw)
            self.assertEqual(get("/api/loja/nao-existe")[0], 404)
            self.assertEqual(get("/loja/nao-existe")[0], 404)
            self.assertEqual(get("/api/store/settings")[0], 401)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
