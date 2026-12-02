"""Atualização pontual das margens do admin sem alterar taxas nem dados da loja.

Na VPS: OFORNECEDOR_DB_DIR=/var/lib/ofornecedor-db python3 scripts/apply_admin_margins.py
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import access_control  # noqa: E402
from scripts.configurar_admin_loja import ADMIN_RULES  # noqa: E402


MODEL_MARGINS = {
    model: rule
    for model, rule in ADMIN_RULES["models"].items()
    if "proled" in model
}


def apply():
    current = access_control.get_store_settings("admin")
    rules = current["rules"]
    categories = dict(rules.get("categories") or {})
    categories["cpo"] = dict(ADMIN_RULES["categories"]["cpo"])
    models = dict(rules.get("models") or {})
    models.update({model: dict(rule) for model, rule in MODEL_MARGINS.items()})
    updated_rules = {**rules, "categories": categories, "models": models}

    saved = access_control.save_store_settings("admin", {
        "storeName": current.get("storeName") or "",
        "slug": current.get("slug") or "",
        "publicEnabled": bool(current.get("publicEnabled")),
        "rules": updated_rules,
    })
    if saved["fees"] != current["fees"]:
        raise RuntimeError("As taxas do admin foram alteradas inesperadamente.")
    if saved["rules"]["categories"].get("cpo") != categories["cpo"]:
        raise RuntimeError("A margem universal de CPO não foi salva corretamente.")
    for model, rule in MODEL_MARGINS.items():
        if saved["rules"]["models"].get(model) != rule:
            raise RuntimeError(f"A margem do modelo {model} não foi salva corretamente.")
    return saved


if __name__ == "__main__":
    apply()
    print("Margens do admin atualizadas; taxas e demais configurações preservadas.")
