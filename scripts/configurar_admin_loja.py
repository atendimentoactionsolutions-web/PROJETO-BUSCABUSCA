"""Grava na conta `admin` as margens e taxas combinadas (30/11/2026).

Uso na VPS:  cd /opt/disparador-fornecedores && OFORNECEDOR_DB_DIR=/var/lib/ofornecedor-db python3 scripts/configurar_admin_loja.py
Mantém nome da loja, link público e logo já cadastrados; só substitui margens e taxas.
Para atualizar somente as margens existentes sem sobrescrever taxas, use scripts/apply_admin_margins.py.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import access_control  # noqa: E402


def fixed(value):
    return {"type": "fixed", "value": value}


# Margens em reais por unidade. Prioridade: exceção do modelo > seminovo > regras por nome (ordem abaixo) > categoria > padrão.
ADMIN_RULES = {
    "default": fixed(500),                      # produto sem enquadramento
    "categories": {
        "seminovos": fixed(600),
        "iphone": fixed(750),
        "mac": fixed(1300),                      # MacBook Pro, Mac mini, Mac Studio, Mac Pro
        "imac": fixed(1500),
        "ipad": fixed(500),
        "watch": fixed(500),
        "airpods": fixed(400),
        "accessories": fixed(100),
        "cpo": {**fixed(750), "overrideSpecific": True},
    },
    "patterns": [
        {"match": "iphone duo", **fixed(2300)},
        {"match": "iphone 18", **fixed(1300)},
        {"match": "macbook max", **fixed(2500)},
        {"match": "macbook air", **fixed(1000)},
        {"match": "macbook pro", **fixed(1300)},
        {"match": "folio", **fixed(400)},
        {"match": "pencil", **fixed(200)},
        {"match": "airtag 4", **fixed(350)},
        {"match": "airtag", **fixed(100)},
        {"match": "magic keyboard", **fixed(400)},
        {"match": "smart keyboard", **fixed(400)},
        {"match": "magic mouse", **fixed(430)},
        {"match": "apple tv", **fixed(500)},
        {"match": "ipad pro", **fixed(750)},
        {"match": "ipad air", **fixed(750)},
        {"match": "watch ultra", **fixed(800)},
        {"match": "s12", **fixed(800)},
    ],
    "models": {
        'macbook pro m5 pro proled 14"': fixed(4000),
        'macbook pro m5 pro proled 16"': fixed(4000),
        'macbook pro m5 max proled 14"': fixed(4500),
        'macbook pro m5 max proled 16"': fixed(4500),
        'macbook pro m4 max 16"': fixed(2500),
        "iphone duo": fixed(2300),
    },
    "seminovoReference": "min",
}

# Taxa base 2,69% + adicional por parcela = taxa total da operação (não é juros mensal).
BASE_RATE = 2.69
EXTRA = {1: 3.05, 2: 1.50, 3: 2.25, 4: 3.00, 5: 3.75, 6: 4.50, 7: 5.25, 8: 6.00, 9: 6.75,
         10: 7.50, 11: 8.25, 12: 9.00, 13: 9.75, 14: 10.50, 15: 11.25, 16: 12.00, 17: 12.75, 18: 13.50}
ADMIN_FEES = {
    "debit": None,
    "credit": {str(n): {"rate": round(BASE_RATE + extra, 2), "on": True} for n, extra in EXTRA.items()},
}


def apply(username="admin"):
    current = access_control.get_store_settings(username)
    return access_control.save_store_settings(username, {
        "storeName": current.get("storeName") or "",
        "slug": current.get("slug") or "",
        "publicEnabled": bool(current.get("publicEnabled")),
        "rules": ADMIN_RULES,
        "fees": ADMIN_FEES,
    })


if __name__ == "__main__":
    user = sys.argv[1] if len(sys.argv) > 1 else "admin"
    saved = apply(user)
    rules, fees = saved["rules"], saved["fees"]
    print(f"OK {user}: {len(rules['patterns'])} regras por nome, {len(rules['models'])} exceções, "
          f"{len(rules['categories'])} categorias, padrão R$ {rules['default']['value']:.2f}, "
          f"parcelas {min(map(int, fees['credit']))}x a {max(map(int, fees['credit']))}x "
          f"(1x {fees['credit']['1']['rate']}%, 18x {fees['credit']['18']['rate']}%)")
