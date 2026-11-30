"""Prévia local da Loja física, margens e taxas (sem WhatsApp, sem dados reais).

Uso:  python3 scripts/preview_loja.py        e abra http://localhost:3055
Login de demonstração: demo / demo123

Sobe o servidor real (painel.PanelHandler) com um banco de contas TEMPORÁRIO e ofertas
de exemplo. Nada é gravado no banco de contas, no catálogo ou nas listas reais; tudo some
ao fechar (Ctrl+C).
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = tempfile.mkdtemp(prefix="ofornecedor-previa-")
os.environ["OFORNECEDOR_DB_DIR"] = os.path.join(TMP, "contas")
os.environ["BUSCABUSCA_ANOMALY_LOG_FILE"] = os.path.join(TMP, "anomalias.json")
os.environ["BUSCABUSCA_PAUSED"] = "1"
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import access_control  # noqa: E402
import painel  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402

access_control.LEGACY_ACCOUNTS_FILE = os.path.join(TMP, "sem-legado.json")
access_control.LEGACY_SECRET_FILE = os.path.join(TMP, "sem-segredo.txt")
painel.PRODUTOS_FILE = os.path.join(TMP, "produtos_dia.json")
painel.bridge_status_lite = lambda: {"status": "PREVIA", "communitiesCount": 0}

today = painel.get_today_str()
base = dict(categoria="iPhones", condicao="Novo / Lacrado", data=today, hora="10:00:00",
            origem="Prévia", telefone="5511900000000")
exemplos = [
    ("IPHONE 18 PRO MAX", "256GB", "BURGUNDY", 8700), ("IPHONE 18 PRO MAX", "256GB", "PRETO", 8450),
    ("IPHONE 18 PRO MAX", "512GB", "PRATA", 10550), ("IPHONE 18 PRO", "256GB", "PRETO", 8000),
    ("IPHONE 17 PRO MAX", "256GB", "LARANJA", 7450), ("IPHONE 17 PRO MAX", "256GB", "AZUL", 7500),
    ("IPHONE 17", "256GB", "LAVANDA", 5250), ("IPHONE 17", "256GB", "PRETO", 5200),
    ("IPHONE 16", "128GB", "PRETO", 4500), ("IPHONE 16", "128GB", "ROSA", 4550),
]
rows = [dict(base, modelo=m, capacidade=c, cor=cor, preco=p, fornecedor=f"Fornecedor {i % 3 + 1}")
        for i, (m, c, cor, p) in enumerate(exemplos)]
rows += [
    dict(base, modelo="IPHONE 15", capacidade="128GB", cor="AZUL", preco=2550, condicao="Seminovo", fornecedor="Fornecedor 2"),
    dict(base, modelo="IPHONE 14 PRO MAX", capacidade="256GB", cor="ROXO", preco=3300, condicao="Seminovo", fornecedor="Fornecedor 1"),
    dict(base, modelo="AIRPODS PRO 3", categoria="AirPods", capacidade="-", cor="BRANCO", preco=1650, fornecedor="Fornecedor 3"),
]
painel.save_produtos(rows)

access_control.init_db()
access_control.create_account("demo", "demo123", name="Loja Demo", expires_at="2099-12-31")
access_control.save_store_settings("demo", {
    "storeName": "Loja Demo", "slug": "loja-demo", "publicEnabled": True,
    "rules": {"default": {"type": "percent", "value": 10}, "categories": {"iphone": {"type": "fixed", "value": 400}}},
    "fees": {"debit": 1.2, "credit": {"1": 3.5, "6": 9.8, "10": 12.9, "12": 14.9, "18": {"rate": 19.9, "on": False}, "21": 22.9}},
})

port = int(os.environ.get("PREVIA_PORTA", "3055"))
server = ThreadingHTTPServer(("127.0.0.1", port), painel.PanelHandler)
print(f"\n  Prévia pronta: http://localhost:{port}")
print("  Login: demo / demo123")
print(f"  Link público de exemplo: http://localhost:{port}/loja/loja-demo")
print("  (dados de exemplo; nada real é alterado — Ctrl+C para sair)\n", flush=True)
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
