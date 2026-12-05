import _runtime_isolation  # noqa: F401  (deve vir antes de painel/price_guardian)
import gzip
import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import access_control
import painel
from scripts.apply_admin_margins import apply as apply_admin_margins
from price_guardian import compute_dfu_delta


class AccessControlTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db_dir = os.path.join(self.folder.name, "db_isolado")
        self.prod_file = os.path.join(self.folder.name, "produtos_dia.json")
        self.patches = [
            patch.dict(os.environ, {"OFORNECEDOR_DB_DIR": self.db_dir}),
            patch.object(access_control, "LEGACY_ACCOUNTS_FILE", os.path.join(self.folder.name, "legacy_none.json")),
            patch.object(access_control, "LEGACY_SECRET_FILE", os.path.join(self.folder.name, "legacy_sec_none.txt")),
            patch.object(access_control, "_secret_cache", None),
            patch.object(painel, "PRODUTOS_FILE", self.prod_file),
        ]
        for p in self.patches:
            p.start()

    def test_store_margin_sanitizer_accepts_separate_mac_family_categories(self):
        clean = access_control.sanitize_store_rules({
            "categories": {
                "mac": {"type": "fixed", "value": 1300},
                "mac-mini": {"type": "fixed", "value": 700},
                "mac-studio": {"type": "fixed", "value": 1800},
                "cpo": {"type": "fixed", "value": 750, "overrideSpecific": True},
            }
        })
        self.assertEqual(clean["categories"]["mac-mini"], {"type": "fixed", "value": 700.0})
        self.assertEqual(clean["categories"]["mac-studio"], {"type": "fixed", "value": 1800.0})
        self.assertEqual(clean["categories"]["cpo"], {
            "type": "fixed", "value": 750.0, "overrideSpecific": True,
        })

    def test_cpo_specific_override_flag_is_not_accepted_for_other_categories(self):
        clean = access_control.sanitize_store_rules({
            "categories": {
                "iphone": {"type": "fixed", "value": 750, "overrideSpecific": True},
            }
        })
        self.assertEqual(clean["categories"]["iphone"], {"type": "fixed", "value": 750.0})

    def test_admin_margin_update_preserves_fees_and_unrelated_rules(self):
        current = access_control.get_store_settings("admin")
        rules = current["rules"]
        rules["categories"]["accessories"] = {"type": "fixed", "value": 125}
        fees = {
            "debit": {"rate": 1.5, "on": False},
            "credit": {"1": {"rate": 5.74, "on": True}},
        }
        seeded = access_control.save_store_settings("admin", {
            "storeName": current["storeName"],
            "slug": current["slug"],
            "publicEnabled": current["publicEnabled"],
            "rules": rules,
            "fees": fees,
        })

        updated = apply_admin_margins()

        self.assertEqual(updated["fees"], seeded["fees"])
        self.assertEqual(updated["rules"]["categories"]["accessories"], {"type": "fixed", "value": 125.0})
        self.assertEqual(updated["rules"]["categories"]["cpo"], {
            "type": "fixed", "value": 750.0, "overrideSpecific": True,
        })
        self.assertEqual(updated["rules"]["models"]['macbook pro m5 pro proled 14"']["value"], 4000.0)
        self.assertEqual(updated["rules"]["models"]['macbook pro m5 max proled 16"']["value"], 4500.0)

    def test_store_settings_without_slug_keeps_public_link(self):
        access_control.save_store_settings("admin", {"slug": "minha-loja", "publicEnabled": True})
        kept = access_control.save_store_settings("admin", {"fees": {"debit": {"rate": 1.5, "on": True}}})
        self.assertEqual(kept["slug"], "minha-loja")
        self.assertTrue(kept["publicEnabled"])

    def test_sqlite_persistence_survives_restart_and_never_overwrites_passwords(self):
        access_control.init_db()
        access_control.create_account("cliente1", "abc123", name="Cliente Um", expires_at="2099-05-01")
        access_control.change_account_password("cledson", "nova_master_99")
        # Simula novo deploy / reinício completo do processo (init_db + load_accounts novamente)
        access_control._secret_cache = None
        access_control.init_db()
        accounts = {a["username"]: a for a in access_control.list_accounts()}
        self.assertIn("cliente1", accounts)
        self.assertEqual(accounts["cliente1"]["expires_at"], "2099-05-01")
        # Senha alterada do master permanece preservada (não volta para "cledson")
        self.assertFalse(access_control.authenticate("cledson", "cledson")[0])
        self.assertTrue(access_control.authenticate("cledson", "nova_master_99")[0])
        # Backup automático foi gerado na pasta isolada
        info = access_control.db_info()
        self.assertEqual(info["engine"], "sqlite3")
        self.assertTrue(os.path.exists(info["path"]))
        self.assertGreaterEqual(info["backupsCount"], 2)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.folder.cleanup()

    def test_defaults_and_exclusive_dfu_rule(self):
        accounts = {a["username"]: a for a in access_control.list_accounts()}
        self.assertIn("cledson", accounts)
        self.assertIn("admin", accounts)
        self.assertEqual(accounts["cledson"]["role"], "master")
        self.assertFalse(accounts["cledson"]["dfu_enabled"])
        self.assertEqual(accounts["admin"]["role"], "user")
        self.assertTrue(accounts["admin"]["dfu_enabled"])

        # Novo login criado sempre entra SEM DFU e sem permissão master
        client = access_control.create_account("joao", "1234", name="Loja do João", expires_at="2099-12-31")
        self.assertEqual(client["role"], "user")
        self.assertFalse(client["dfu_enabled"])
        self.assertEqual(client["status"], "ativo")

        # Somente admin recebe DFU; clientes e master recebem preço base.
        sample = [
            {"modelo": "IPHONE 17 PRO MAX", "categoria": "iPhones", "condicao": "Novo / Lacrado", "preco": 7500},
            {"modelo": "IPHONE DUO", "categoria": "iPhones", "condicao": "Novo / Lacrado", "preco": 14500},
            {"modelo": "MACBOOK AIR M5 13\"", "categoria": "MacBook & iMac", "condicao": "Novo / Lacrado", "preco": 8000},
            {"modelo": "IPHONE 15", "categoria": "iPhones", "condicao": "Seminovo", "preco": 2500},
        ]
        p_admin_off = access_control.apply_user_pricing(sample, True, compute_dfu_delta)
        p_cledson = access_control.apply_user_pricing(sample, False, compute_dfu_delta)
        p_admin_forced = access_control.apply_user_pricing(sample, True, lambda item: compute_dfu_delta(item, force=True))
        self.assertEqual([x["preco"] for x in p_admin_off], [7600.0, 14700.0, 8200.0, 2500.0])
        self.assertEqual([x["preco"] for x in p_cledson], [7500, 14500, 8000, 2500])
        self.assertEqual([x["preco"] for x in p_admin_forced], [7600.0, 14700.0, 8200.0, 2500.0])

    def test_security_alerts_deduplicate_and_keep_customer_access(self):
        access_control.create_account("cliente", "senha")
        now = int(time.time())
        with patch.object(access_control.time, "time", return_value=now):
            for i in range(16):
                access_control.customer_activity("cliente", "reveal", f"192.0.2.{i % 3 + 1}", str(i))
        alerts = access_control.list_customer_risk_alerts()
        self.assertEqual({(a["kind"], a["magnitude"]) for a in alerts}, {("ips", 3), ("contacts", 15)})
        self.assertTrue(all(set(a) == {"username", "kind", "observed", "magnitude"} for a in alerts))

        with patch.object(access_control.time, "time", return_value=now + 3601):
            for i in range(15):
                access_control.customer_activity("cliente", "reveal", f"192.0.2.{i % 3 + 1}", str(i))
        alerts = access_control.list_customer_risk_alerts()
        self.assertEqual(len(alerts), 4)
        self.assertEqual(sum(a["observed"] == now for a in alerts), 2)

    def test_login_alerts_for_failed_attempts_and_rapid_ip_change(self):
        access_control.create_account("cliente", "senha")
        now = int(time.time())
        with patch.object(access_control.time, "time", return_value=now):
            for _ in range(5):
                access_control.record_failed_login("cliente", "192.0.2.10")
            access_control.customer_activity("cliente", "login", "192.0.2.10")
            access_control.customer_activity("cliente", "login", "192.0.2.11")
        alerts = access_control.list_customer_risk_alerts()
        self.assertEqual({(a["kind"], a["magnitude"]) for a in alerts},
                         {("failed_login", 5), ("rapid_ip", 2)})

    def test_security_alert_list_is_limited_and_excludes_test_events(self):
        access_control.init_db()
        conn = access_control._connect()
        try:
            conn.executemany("INSERT INTO customer_risk_alerts(username,kind,observed,magnitude,sent) VALUES (?,?,?,?,?)",
                             [("cliente", "ips", i, 3, 10 if i == 102 else None) for i in range(103)])
            conn.execute("INSERT INTO customer_risk_alerts(username,kind,observed,magnitude) VALUES (?,?,?,?)",
                         ("cliente-exemplo", "test", 1000, 3))
            conn.commit()
        finally:
            conn.close()
        alerts = access_control.list_customer_risk_alerts()
        self.assertEqual(len(alerts), 100)
        self.assertEqual([a["observed"] for a in alerts], list(range(102, 2, -1)))
        self.assertTrue(all(a["kind"] == "ips" for a in alerts))

    def test_pause_password_change_expiry_and_delete(self):
        access_control.create_account("maria", "senha1", name="Maria", expires_at="2099-12-31")
        ok, _, _, tok1 = access_control.authenticate("maria", "senha1")
        ok2, _, _, tok2 = access_control.authenticate("maria", "senha1")
        self.assertTrue(ok and ok2)
        # O login mais recente revoga a sessão anterior.
        self.assertIsNone(access_control.verify_session_token(tok1))
        self.assertIsNotNone(access_control.verify_session_token(tok2))

        # Pausar corta sessões imediatamente e impede novo login
        access_control.set_account_active("maria", False)
        self.assertIsNone(access_control.verify_session_token(tok1))
        ok_p, err_p, _, _ = access_control.authenticate("maria", "senha1")
        self.assertFalse(ok_p)
        self.assertIn("pausada", err_p.lower())

        # Reativar e trocar senha invalida token antigo
        access_control.set_account_active("maria", True)
        access_control.change_account_password("maria", "nova99")
        self.assertIsNone(access_control.verify_session_token(tok1))
        ok_old, _, _, _ = access_control.authenticate("maria", "senha1")
        self.assertFalse(ok_old)
        ok_new, _, _, tok3 = access_control.authenticate("maria", "nova99")
        self.assertTrue(ok_new)
        self.assertIsNotNone(access_control.verify_session_token(tok3))

        # Vencimento no passado bloqueia automaticamente
        access_control.update_account_expiry("maria", "2020-01-01")
        self.assertIsNone(access_control.verify_session_token(tok3))
        ok_exp, err_exp, _, _ = access_control.authenticate("maria", "nova99")
        self.assertFalse(ok_exp)
        self.assertIn("vencido", err_exp.lower())

        # Remover cliente funciona; remover master ou admin exclusivo é protegido
        self.assertTrue(access_control.delete_account("maria"))
        with self.assertRaises(ValueError):
            access_control.delete_account("cledson")
        with self.assertRaises(ValueError):
            access_control.delete_account("admin")

    def test_http_login_routes_role_isolation_and_per_user_dfu(self):
        today = painel.get_today_str()
        painel.save_produtos([
            dict(modelo="IPHONE 17 PRO MAX", categoria="iPhones", capacidade="256GB", cor="LARANJA",
                 preco=7500, condicao="Novo / Lacrado", fornecedor="F1", telefone="5511999990001",
                 data=today, hora="10:00:00"),
        ])
        server = ThreadingHTTPServer(("127.0.0.1", 0), painel.PanelHandler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()

        ext_headers = {"Host": "buscabusca.srv2058756.hstgr.cloud", "X-Forwarded-For": "203.0.113.10"}

        def req(method, path, body=None, headers=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            h = dict(headers or {})
            payload = None
            if body is not None:
                payload = json.dumps(body).encode("utf-8")
                h["Content-Type"] = "application/json"
            conn.request(method, path, body=payload, headers=h)
            resp = conn.getresponse()
            raw = resp.read()
            hdrs = dict(resp.getheaders())
            if hdrs.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            data = raw.decode("utf-8")
            conn.close()
            return resp.status, hdrs, data

        try:
            with patch.object(painel, "bridge_status_lite", return_value={"status": "CONNECTED", "communitiesCount": 10}):
                # 1. Visitante externo sem login -> redireciona para /login e bloqueia /api/products com 401
                st, hdrs, _ = req("GET", "/", headers=ext_headers)
                self.assertEqual(st, 302)
                self.assertEqual(hdrs.get("Location"), "/login")
                st_api, _, _ = req("GET", "/api/products", headers=ext_headers)
                self.assertEqual(st_api, 401)

                # 2. Chamada local direta 127.0.0.1 (sem proxy, ex: integração VPS) continua 200 com preço base
                st_loc, _, raw_loc = req("GET", "/api/products", headers={"Host": f"127.0.0.1:{port}"})
                self.assertEqual(st_loc, 200)
                self.assertEqual(json.loads(raw_loc)["products"][0]["preco"], 7500)

                # 3. Login como `admin` -> DFU ativo e SEM acesso a /admin ou /api/accounts
                st_la, hdrs_la, _ = req("POST", "/api/auth/login", {"username": "admin", "password": "admin"}, headers=ext_headers)
                self.assertEqual(st_la, 200)
                cookie_admin = hdrs_la.get("Set-Cookie", "").split(";", 1)[0]
                st_pa, _, raw_pa = req("GET", "/api/products", headers={**ext_headers, "Cookie": cookie_admin})
                self.assertEqual(st_pa, 200)
                data_pa = json.loads(raw_pa)
                self.assertTrue(data_pa["dfuApplied"])
                self.assertEqual(data_pa["products"][0]["preco"], 7600)
                st_adm_deny, hdrs_adm_deny, _ = req("GET", "/admin", headers={**ext_headers, "Cookie": cookie_admin})
                self.assertEqual(st_adm_deny, 302)
                self.assertEqual(hdrs_adm_deny.get("Location"), "/")
                st_acc_deny, _, _ = req("GET", "/api/accounts", headers={**ext_headers, "Cookie": cookie_admin})
                self.assertEqual(st_acc_deny, 403)

                # 4. Login como `cledson` (master) -> vê SEM DFU (7500), acessa /admin e cria cliente `lucas`
                st_lm, hdrs_lm, _ = req("POST", "/api/auth/login", {"username": "cledson", "password": "cledson"}, headers=ext_headers)
                self.assertEqual(st_lm, 200)
                cookie_master = hdrs_lm.get("Set-Cookie", "").split(";", 1)[0]
                st_pm, _, raw_pm = req("GET", "/api/products", headers={**ext_headers, "Cookie": cookie_master})
                self.assertEqual(st_pm, 200)
                self.assertEqual(json.loads(raw_pm)["products"][0]["preco"], 7500)
                st_adm_ok, _, _ = req("GET", "/admin", headers={**ext_headers, "Cookie": cookie_master})
                self.assertEqual(st_adm_ok, 200)
                st_cr, _, raw_cr = req("POST", "/api/accounts/create",
                                       {"username": "lucas", "password": "123", "name": "Lucas"},
                                       headers={**ext_headers, "Cookie": cookie_master})
                self.assertEqual(st_cr, 200, raw_cr)

                # 5. Cliente `lucas` loga -> vê SEM DFU (7500) e NÃO acessa /admin
                st_lc, hdrs_lc, _ = req("POST", "/api/auth/login", {"username": "lucas", "password": "123"}, headers=ext_headers)
                self.assertEqual(st_lc, 200)
                cookie_lucas = hdrs_lc.get("Set-Cookie", "").split(";", 1)[0]
                client_headers = {**ext_headers, "Cookie": cookie_lucas}
                self.assertEqual(req("GET", "/api/products", headers=client_headers)[0], 401)
                import re
                def open_screen():
                    page = req("GET", "/", headers=client_headers)[2]
                    return re.search(r'name="catalog-screen" content="([a-f0-9]+)"', page).group(1)
                client_headers["X-Catalog-Screen"] = open_screen()
                old_headers = client_headers.copy()
                client_headers["X-Catalog-Screen"] = open_screen()
                self.assertEqual(req("GET", "/api/products", headers=old_headers)[0], 401)
                st_pc, _, raw_pc = req("GET", "/api/products", headers=client_headers)
                self.assertEqual(st_pc, 200)
                customer_group = json.loads(raw_pc)["groups"][0]
                self.assertEqual(customer_group["minimum"], 7500)
                self.assertEqual(customer_group["offers"][0]["fornecedor"], "F1")
                self.assertEqual(customer_group["variants"][0]["offers"][0]["fornecedor"], "F1")
                self.assertNotIn('5511999990001', raw_pc)
                self.assertNotIn('"telefone"', raw_pc)
                self.assertNotIn('"linhaOriginal"', raw_pc)
                ref = customer_group["offers"][0]["supplierRef"]
                for _ in range(41):
                    status, _, contact = req("POST", "/api/customer/contact", {"ref":ref}, headers=client_headers)
                    self.assertEqual(status, 200)
                    self.assertEqual(json.loads(contact)["fornecedor"], "F1")
                self.assertEqual(access_control.list_customer_risk_alerts(), [])
                st_c_adm, _, _ = req("GET", "/admin", headers=client_headers)
                self.assertEqual(st_c_adm, 302)

                # 6. Cache ETag (304 Not Modified), Gzip e invalidação instantânea ao atualizar preço
                st_g, hdrs_g, _ = req("GET", "/api/products", headers={**client_headers, "Accept-Encoding": "gzip"})
                self.assertEqual(st_g, 200)
                self.assertEqual(hdrs_g.get("Content-Encoding"), "gzip")
                etag1 = hdrs_g.get("ETag")
                self.assertTrue(etag1)
                st_304, _, _ = req("GET", "/api/products", headers={**client_headers, "If-None-Match": etag1})
                self.assertEqual(st_304, 304)
                # Atualiza preço -> invalida cache na hora para lucas e admin.
                painel.save_produtos([
                    dict(modelo="IPHONE 17 PRO MAX", categoria="iPhones", capacidade="256GB", cor="LARANJA",
                         preco=7400, condicao="Novo / Lacrado", fornecedor="F1", telefone="5511999990001",
                         data=today, hora="10:05:00"),
                ])
                st_new_l, hdrs_new_l, raw_new_l = req("GET", "/api/products", headers={**client_headers, "If-None-Match": etag1})
                self.assertEqual(st_new_l, 200)
                self.assertNotEqual(hdrs_new_l.get("ETag"), etag1)
                self.assertEqual(json.loads(raw_new_l)["groups"][0]["minimum"], 7400)
                st_new_a, _, raw_new_a = req("GET", "/api/products", headers={**ext_headers, "Cookie": cookie_admin})
                self.assertEqual(st_new_a, 200)
                data_new_a = json.loads(raw_new_a)
                self.assertEqual(data_new_a["products"][0]["preco"], 7500)
                self.assertEqual(data_new_a["appVersion"], painel.APP_VERSION)

                # 7. Auto-atualização em abas abertas: /api/ping expõe appVersion, catalogVersion e settingsVersion
                st_p1, _, raw_p1 = req("GET", "/api/ping", headers=ext_headers)
                self.assertEqual(st_p1, 200)
                ping1 = json.loads(raw_p1)
                self.assertTrue(ping1["ok"])
                self.assertEqual(ping1["appVersion"], painel.APP_VERSION)
                # Salvar produtos incrementa catalogVersion; salvar configurações incrementa settingsVersion
                painel.save_produtos([
                    dict(modelo="IPHONE 17 PRO MAX", categoria="iPhones", capacidade="256GB", cor="LARANJA",
                         preco=7350, condicao="Novo / Lacrado", fornecedor="F1", telefone="5511999990001",
                         data=today, hora="10:10:00"),
                ])
                st_set, _, _ = req("POST", "/api/store/settings", {"storeName": "Loja Live"},
                                   headers={**ext_headers, "Cookie": cookie_admin})
                self.assertEqual(st_set, 200)
                st_p2, _, raw_p2 = req("GET", "/api/ping", headers=ext_headers)
                self.assertEqual(st_p2, 200)
                ping2 = json.loads(raw_p2)
                self.assertGreater(ping2["catalogVersion"], ping1["catalogVersion"])
                self.assertGreater(ping2["settingsVersion"], ping1["settingsVersion"])
                # Assets estáticos respondem com ETag da versão atual e 304 quando já atualizados
                st_js, hdrs_js, _ = req("GET", "/catalog-ui.js", headers=ext_headers)
                self.assertEqual(st_js, 200)
                self.assertEqual(hdrs_js.get("ETag"), f'"{painel.APP_VERSION}"')
                st_js304, _, _ = req("GET", "/catalog-ui.js", headers={**ext_headers, "If-None-Match": hdrs_js.get("ETag")})
                self.assertEqual(st_js304, 304)
                st_contact_js, _, _ = req("GET", "/supplier-contact.js", headers=ext_headers)
                self.assertEqual(st_contact_js, 200)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
