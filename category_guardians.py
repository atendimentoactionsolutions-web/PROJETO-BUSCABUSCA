"""Robôs especialistas por categoria com aprendizado contínuo (ciclo de 7 dias).

Cada categoria possui um guardião dedicado e leve (< 50 ms no total por ciclo de 5 min):
- cat_iphone_novos:       iPhones Novos / Lacrados (Duo, 18, 17, 16, 15, 14)
- cat_seminovos:          Seminovos (faixa 13..17 Pro Max, unificação de condições e menor valor)
- cat_mac:                MacBooks & iMac (RAM + SSD + polegadas + chips M1..M6/Neo)
- cat_ipad:               iPads (Pro, Air, Mini 7 / Mini A20 Pro 8.5", iPad 11, Wi-Fi vs Cellular)
- cat_watch:              Apple Watch (Ultra, S9..S12, SE, tamanho mm, GPS vs Cellular)
- cat_airpods_acessorios: AirPods, Acessórios Apple & CPO
"""
import json
import os
import re
import time
from collections import defaultdict

from price_guardian import (
    DISCONTINUED_NEW_IPHONE_RE,
    _is_allowed_seminovo_iphone,
    _is_seminovo_condition,
    classify_vitrine_category,
    validate_product,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_LEARNING_FILE = os.path.join(BASE_DIR, "aprendizado_categorias.json")
TRAINING_TARGET_DAYS = 7

CATEGORY_ROBOT_SPECS = (
    ("cat_iphone_novos", "Robô iPhones Novos"),
    ("cat_seminovos", "Robô Seminovos"),
    ("cat_mac", "Robô MacBooks & iMac"),
    ("cat_ipad", "Robô iPad"),
    ("cat_watch", "Robô Apple Watch"),
    ("cat_airpods_acessorios", "Robô AirPods, Acessórios & CPO"),
)

CATEGORY_ROBOT_LABELS = dict(CATEGORY_ROBOT_SPECS)

_STORAGE_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:GB|TB)\b", re.I)
_RAM_SSD_RE = re.compile(r"\b\d+\s*/\s*\d+\s*(?:GB|TB)\b|\b\d+\s*GB\s*RAM\b", re.I)
_MAC_INCHES_RE = re.compile(r'\b(?:13|14|15|16|24)(?:\.\d+)?"|\b(?:13|14|15|16|24)\s*(?:POLEGADAS?|INCH)\b', re.I)
_WATCH_MM_RE = re.compile(r"\b(?:38|40|41|42|44|45|46|49)\s*MM\b", re.I)
_IPAD_SCREEN_RE = re.compile(r'\b(?:8\.3|8\.5|10\.9|11|12\.9|13)"', re.I)


def learning_file_path():
    return os.environ.get("BUSCABUSCA_CATEGORY_LEARNING_FILE") or DEFAULT_LEARNING_FILE


def _atomic_write_json(path, data):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_learning_state(path=None):
    target = path or learning_file_path()
    if os.path.exists(target):
        try:
            with open(target, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("robots"), dict):
                return data
        except (OSError, ValueError, TypeError):
            pass
    return {
        "startedAt": time.strftime("%Y-%m-%d"),
        "targetDays": TRAINING_TARGET_DAYS,
        "robots": {},
    }


def _median(values):
    ordered = sorted(float(v) for v in values if v and float(v) > 0)
    if not ordered:
        return 0.0
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[mid], 2)
    return round((ordered[mid - 1] + ordered[mid]) / 2.0, 2)


def classify_robot_bucket(product):
    """Mapeia uma oferta para exatamente um dos 6 robôs especialistas de categoria."""
    if not isinstance(product, dict):
        return "cat_airpods_acessorios"
    model = str(product.get("modelo") or "").upper()
    cond = str(product.get("condicao") or "").upper()
    cat = str(product.get("categoria") or "").upper()

    if "CPO" in model or "CPO" in cond:
        return "cat_airpods_acessorios"
    if product.get("is_seminovo") or _is_seminovo_condition(cond, cat):
        return "cat_seminovos"

    vit = classify_vitrine_category(product)
    if vit == "SEMI":
        return "cat_seminovos"
    if vit == "IPH":
        return "cat_iphone_novos"
    if vit in ("MCB", "IMAC", "MAC"):
        return "cat_mac"
    if vit == "IPAD":
        return "cat_ipad"
    if vit in ("RLG", "WATCH"):
        return "cat_watch"
    return "cat_airpods_acessorios"


def _audit_single_offer(robot_key, item):
    """Retorna (keep: bool, reason: str, sanitized: dict | None) para a regra da categoria."""
    model = str(item.get("modelo") or "").strip().upper()
    cap = str(item.get("capacidade") or "").strip().upper()
    cor = str(item.get("cor") or "").strip().upper()
    preco = float(item.get("preco") or 0)
    if not model or preco <= 0:
        return False, "OFERTA_INVALIDA", None
    if not cor or cor in ("-", "COR NÃO INFORMADA", "COR NAO INFORMADA"):
        return False, "SEM_COR", None

    allow_semi = robot_key == "cat_seminovos"
    valid, reason, cleaned = validate_product(dict(item), allow_seminovo=allow_semi, log_anomalies=False)
    if not valid or not cleaned:
        return False, reason or "VALIDACAO_REJEITADA", None

    c_model = str(cleaned.get("modelo") or "").upper()
    c_cap = str(cleaned.get("capacidade") or "").upper()

    if robot_key == "cat_iphone_novos":
        if DISCONTINUED_NEW_IPHONE_RE.search(c_model):
            return False, "IPHONE_DESCONTINUADO_EM_NOVOS", None
        if not _STORAGE_RE.search(c_cap):
            return False, "IPHONE_NOVO_SEM_GB", None
    elif robot_key == "cat_seminovos":
        if "IPHONE" in c_model and not _is_allowed_seminovo_iphone(c_model):
            return False, "SEMINOVO_FORA_DA_FAIXA_13_17", None
        if "IPHONE" in c_model and not _STORAGE_RE.search(c_cap):
            return False, "SEMINOVO_SEM_GB", None
    elif robot_key == "cat_mac":
        if not (_RAM_SSD_RE.search(c_cap) or (_STORAGE_RE.search(c_cap) and "/" in c_cap)):
            return False, "MAC_SEM_RAM_OU_SSD", None
        if "MACBOOK" in c_model and not _MAC_INCHES_RE.search(c_model):
            return False, "MACBOOK_SEM_POLEGADAS", None
    elif robot_key == "cat_ipad":
        if not _STORAGE_RE.search(c_cap):
            return False, "IPAD_SEM_GB", None
        if re.search(r"\bIPAD\s+(?:PRO|AIR)\b", c_model) and not _IPAD_SCREEN_RE.search(c_model):
            # Permite se já possui polegadas no modelo (ex: 11" ou 13")
            if not re.search(r"\b(?:10\.9|11|12\.9|13)\b", c_model):
                return False, "IPAD_SEM_POLEGADAS", None
    elif robot_key == "cat_watch":
        if not (_WATCH_MM_RE.search(c_cap) or _WATCH_MM_RE.search(c_model)):
            return False, "WATCH_SEM_MM", None
    elif robot_key == "cat_airpods_acessorios":
        if "AIRPODS" in c_model and preco < 400:
            return False, "AIRPODS_ABAIXO_DO_PISO", None
        if "APPLE TV" not in c_model and "CPO" not in c_model and "CPO" not in str(cleaned.get("condicao") or "").upper():
            if "IPHONE" not in c_model and _STORAGE_RE.search(c_cap):
                return False, "ACESSORIO_COM_ARMAZENAMENTO", None

    return True, "OK", cleaned


def _update_robot_learning(state, robot_key, kept_items, removed_count, duplicate_conditions_count, today_iso):
    robots_mem = state.setdefault("robots", {})
    mem = robots_mem.setdefault(
        robot_key,
        {
            "label": CATEGORY_ROBOT_LABELS.get(robot_key, robot_key),
            "daysObserved": [],
            "modelsLearned": {},
            "fixesAppliedTotal": 0,
            "runsCount": 0,
            "lastRun": None,
        },
    )
    days = mem.setdefault("daysObserved", [])
    if kept_items and today_iso not in days:
        days.append(today_iso)
        days[:] = sorted(days)[-30:]

    models_map = defaultdict(list)
    colors_map = defaultdict(set)
    for item in kept_items:
        key = f"{item.get('modelo', '')} | {item.get('capacidade', '-')}".strip()
        models_map[key].append(float(item.get("preco") or 0))
        colors_map[key].add(str(item.get("cor") or "-"))

    learned = mem.setdefault("modelsLearned", {})
    for model_key, prices in models_map.items():
        if not prices:
            continue
        prev = learned.get(model_key, {})
        learned[model_key] = {
            "minPrice": round(min(prices), 2),
            "medianPrice": _median(prices),
            "offersSeen": len(prices),
            "colors": sorted(colors_map[model_key]),
            "seenDays": prev.get("seenDays", 0) + (0 if prev.get("lastSeen") == today_iso else 1),
            "lastSeen": today_iso,
        }

    # Mantém o arquivo leve (máximo 250 modelos mais recentes por categoria)
    if len(learned) > 250:
        ordered = sorted(learned.items(), key=lambda kv: kv[1].get("lastSeen", ""), reverse=True)[:250]
        mem["modelsLearned"] = dict(ordered)

    mem["fixesAppliedTotal"] = int(mem.get("fixesAppliedTotal", 0)) + int(removed_count)
    mem["runsCount"] = int(mem.get("runsCount", 0)) + 1
    mem["lastRun"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    mem["lastUnifiedConditions"] = int(duplicate_conditions_count)
    return {
        "trainingDay": min(len(days), TRAINING_TARGET_DAYS),
        "targetDays": TRAINING_TARGET_DAYS,
        "learnedModelsCount": len(mem["modelsLearned"]),
        "fixesAppliedTotal": mem["fixesAppliedTotal"],
    }


def run_category_guardians_audit(rows, learning_path=None):
    """Executa os 6 robôs especialistas de categoria de forma leve e sem oscilar o catálogo.

    Retorna `(healed_rows, reports_by_robot, overall_changed, removed_items)`.
    """
    now_str = time.strftime("%d/%m/%Y %H:%M:%S")
    today_iso = time.strftime("%Y-%m-%d")
    state = load_learning_state(learning_path)

    buckets = {key: [] for key, _ in CATEGORY_ROBOT_SPECS}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        buckets[classify_robot_bucket(row)].append(row)

    healed_all = []
    removed_all = []
    reports = {}
    changed = False

    for robot_key, label in CATEGORY_ROBOT_SPECS:
        items = buckets[robot_key]
        kept = []
        removed = []
        actions = []
        unified_variants = 0

        # Para seminovos, conta quantos pares (modelo, capacidade) tinham múltiplas condições
        # (Seminovo vs Ativado vs Deslacrado) que a vitrine unifica no menor valor.
        if robot_key == "cat_seminovos":
            conds_by_mc = defaultdict(set)
            for it in items:
                conds_by_mc[(str(it.get("modelo") or "").upper(), str(it.get("capacidade") or "").upper())].add(
                    str(it.get("condicao") or "").strip().casefold()
                )
            unified_variants = sum(1 for cset in conds_by_mc.values() if len(cset) > 1)

        for item in items:
            ok, reason, cleaned = _audit_single_offer(robot_key, item)
            if not ok or not cleaned:
                removed.append(item)
                actions.append(f"REMOVIDO ({reason}): {item.get('modelo')} {item.get('capacidade')} R$ {item.get('preco')}")
                changed = True
                continue
            kept.append(item)

        healed_all.extend(kept)
        removed_all.extend(removed)

        learn_meta = _update_robot_learning(state, robot_key, kept, len(removed), unified_variants, today_iso)
        unique_models = len({(str(i.get("modelo") or "").upper(), str(i.get("capacidade") or "").upper()) for i in kept})
        lowest_price = round(min((float(i.get("preco") or 0) for i in kept), default=0.0), 2)

        detail_parts = [
            f"{len(kept)} ofertas ({unique_models} modelos)",
            f"{len(removed)} erros removidos" if removed else "0 erros",
        ]
        if robot_key == "cat_seminovos" and unified_variants:
            detail_parts.append(f"{unified_variants} grupos unificados no menor valor")
        detail_parts.append(
            f"treino dia {learn_meta['trainingDay']}/{learn_meta['targetDays']} ({learn_meta['learnedModelsCount']} modelos aprendidos)"
        )

        reports[robot_key] = {
            "robot": robot_key,
            "label": label,
            "checked": now_str,
            "status": "OK",
            "analyzed": len(items),
            "validAfter": len(kept),
            "uniqueModels": unique_models,
            "removed": len(removed),
            "unifiedVariants": unified_variants,
            "lowestPrice": lowest_price,
            "learning": learn_meta,
            "detail": " · ".join(detail_parts),
            "actions": actions[:20],
        }

    try:
        _atomic_write_json(learning_path or learning_file_path(), state)
    except OSError:
        pass

    return healed_all, reports, changed, removed_all
