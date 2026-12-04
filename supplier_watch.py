"""Vigia de queda por fornecedor.

Guarda quantas ofertas cada fornecedor teve em cada dia e avisa quando:
- `queda_no_dia`: as ofertas ativas hoje caíram bem abaixo do pico do próprio dia;
- `abaixo_do_habitual`: o pico de hoje está muito abaixo da mediana dos dias anteriores;
- `sumiu`: fornecedor que costuma mandar lista não apareceu hoje.
Só observa e avisa: nunca altera o catálogo.
"""
import json
import os
import statistics
import time
from datetime import datetime

HISTORY_FILE = "historico_fornecedores.json"
KEEP_DAYS = 14
MIN_BASELINE = 15
MIN_DAYS_FOR_BASELINE = 3
DAY_DROP_RATIO = 0.8
HABITUAL_RATIO = 0.6
MIN_PEAK_FOR_DAY_DROP = 10
HABITUAL_CHECK_HOUR = 11
MISSING_CHECK_HOUR = 12


def _path(root):
    return os.path.join(root, HISTORY_FILE)


def _load(root):
    try:
        with open(_path(root), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("days"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"days": {}}


def record_snapshot(root, day_key, counts):
    """Atualiza o histórico de `day_key` com as contagens atuais (pico e último valor)."""
    data = _load(root)
    day = data["days"].setdefault(day_key, {})
    for name, count in counts.items():
        entry = day.get(name) or {"peak": 0, "last": 0}
        entry["peak"] = max(int(entry.get("peak", 0)), int(count))
        entry["last"] = int(count)
        day[name] = entry
    for name, entry in day.items():
        if name not in counts:
            entry["last"] = 0
    for old in sorted(data["days"])[:-KEEP_DAYS]:
        data["days"].pop(old, None)
    tmp = _path(root) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, _path(root))
    return data


def find_drops(data, day_key, now=None):
    now = now or datetime.now()
    hour = now.hour
    today = data["days"].get(day_key, {})
    previous_days = [d for d in sorted(data["days"]) if d < day_key]
    alerts = []
    suppliers = set(today)
    baselines = {}
    for name in set().union(*[set(data["days"][d]) for d in previous_days]) if previous_days else set():
        peaks = [data["days"][d][name]["peak"] for d in previous_days if name in data["days"][d]]
        if len(peaks) >= MIN_DAYS_FOR_BASELINE:
            baseline = statistics.median(peaks)
            if baseline >= MIN_BASELINE:
                baselines[name] = baseline
                suppliers.add(name)
    for name in sorted(suppliers):
        entry = today.get(name, {"peak": 0, "last": 0})
        peak, last = entry["peak"], entry["last"]
        baseline = baselines.get(name)
        if peak >= MIN_PEAK_FOR_DAY_DROP and last < peak * DAY_DROP_RATIO:
            alerts.append({"supplier": name, "type": "queda_no_dia", "peak": peak, "now": last,
                           "baseline": baseline})
        elif baseline and peak == 0 and hour >= MISSING_CHECK_HOUR:
            alerts.append({"supplier": name, "type": "sumiu", "peak": 0, "now": 0, "baseline": baseline})
        elif baseline and 0 < peak < baseline * HABITUAL_RATIO and hour >= HABITUAL_CHECK_HOUR:
            alerts.append({"supplier": name, "type": "abaixo_do_habitual", "peak": peak, "now": last,
                           "baseline": baseline})
    return alerts


def check(root, day_key, counts, now=None):
    data = record_snapshot(root, day_key, counts)
    return find_drops(data, day_key, now)
