"""Arquivo diário das listas recebidas e segunda leitura das cotações."""
import base64
import binascii
import subprocess
import hashlib
import json
import math
import re
import sqlite3
import time
import threading
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from parser_listas import (clean_line, extract_price_from_line, looks_like_product_header,
                           parse_supplier_message, CURRENCY_PRICE, MONEY_NUMBER, COLOR_ALIASES,
                           excluded_power_accessory, extract_color, extract_colors_list, mac_mini_capacity,
                           MAC_CONFIG_LINE, MAC_CPU_LINE, MAC_INLINE_SPEC, normalize_model_name,
                           IMAGE_OCR_ENABLED, _is_clear_ocr_text)
from price_guardian import validate_product, review_quoted_price
import color_guardian
import apple_reference
import ai_line_reader


live_wakeup = threading.Event()


def database(root):
    directory = Path(root) / "revisao_listas"
    directory.mkdir(mode=0o700, exist_ok=True)
    db = sqlite3.connect(directory / "mensagens.sqlite3", timeout=30)
    db.execute("""CREATE TABLE IF NOT EXISTS mensagens
        (dia TEXT, chave TEXT, dados TEXT NOT NULL, PRIMARY KEY (dia,chave))""")
    db.execute("""CREATE TABLE IF NOT EXISTS transcricoes
        (dia TEXT, chave TEXT, texto TEXT NOT NULL, PRIMARY KEY (dia,chave))""")
    db.execute("""CREATE TABLE IF NOT EXISTS revisoes_ao_vivo
        (dia TEXT, chave TEXT, concluida TEXT, PRIMARY KEY (dia,chave))""")
    db.execute("""CREATE TABLE IF NOT EXISTS resultados_captura
        (dia TEXT NOT NULL, origem TEXT NOT NULL, oferta TEXT NOT NULL,
         timestamp REAL NOT NULL, editada INTEGER NOT NULL, dados TEXT NOT NULL,
         status TEXT NOT NULL, motivo TEXT NOT NULL,
         PRIMARY KEY (dia, origem, oferta))""")
    db.execute("""CREATE TABLE IF NOT EXISTS fornecedores_bloqueados
        (nome TEXT PRIMARY KEY NOT NULL, telefone TEXT NOT NULL DEFAULT '')""")
    db.execute("CREATE INDEX IF NOT EXISTS fornecedores_bloqueados_telefone ON fornecedores_bloqueados(telefone)")
    db.execute("""CREATE TABLE IF NOT EXISTS observacao_semanal
        (id INTEGER PRIMARY KEY CHECK (id=1), inicio REAL NOT NULL, fim REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS observacao_semanal_amostras (
        observado_em REAL PRIMARY KEY, status_whatsapp TEXT NOT NULL,
        produtos INTEGER NOT NULL, fila_pendente INTEGER, fila_falha INTEGER,
        ofertas_confirmadas INTEGER NOT NULL, ofertas_persistidas INTEGER NOT NULL,
        ofertas_ausentes INTEGER NOT NULL, ofertas_retidas INTEGER NOT NULL,
        ofertas_substituidas INTEGER NOT NULL, fontes_pendentes INTEGER NOT NULL,
        cobertura_fora_radar INTEGER NOT NULL, problemas_catalogo INTEGER NOT NULL,
        erros_robo INTEGER NOT NULL, duracao_maxima_robo REAL NOT NULL,
        robos TEXT NOT NULL, motivos_pendencia TEXT NOT NULL
    )""")
    db.execute("""CREATE INDEX IF NOT EXISTS mensagens_origem ON mensagens
        (dia, json_extract(dados, '$.remoteJid'), json_extract(dados, '$.messageId'))""")
    return db


WEEKLY_OBSERVATION_SECONDS = 7 * 24 * 60 * 60
OBSERVATION_ROBOT_STATUSES = {"OK", "ALERTA", "CRITICO", "REVISAR", "ERRO", "ATRASADO", "EXECUTANDO", "AGUARDANDO"}
OBSERVATION_WHATSAPP_STATUSES = {"CONNECTED", "DISCONNECTED", "PAUSADO", "CONNECTING", "QR_READY", "UNAVAILABLE"}


def _observation_count(value, *, optional=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None if optional else 0
    return max(0, int(value))


def _observation_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        raise TypeError("A amostra semanal deve ser um objeto.")
    raw_robots = snapshot.get("robots")
    robots = {}
    if isinstance(raw_robots, dict):
        for name, state in raw_robots.items():
            if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9_-]{1,32}", name) or not isinstance(state, dict):
                continue
            status = state.get("status")
            duration = state.get("durationSeconds")
            robots[name] = {
                "status": status if status in OBSERVATION_ROBOT_STATUSES else "AGUARDANDO",
                "durationSeconds": max(0.0, float(duration)) if isinstance(duration, (int, float))
                and not isinstance(duration, bool) and math.isfinite(duration) else 0.0,
            }

    raw_capture = snapshot.get("capture")
    capture = raw_capture if isinstance(raw_capture, dict) else {}
    raw_coverage = snapshot.get("coverage")
    coverage = raw_coverage if isinstance(raw_coverage, dict) else {}
    raw_catalog = snapshot.get("catalog")
    catalog = raw_catalog if isinstance(raw_catalog, dict) else {}
    raw_reasons = capture.get("pendingReasons")
    reasons = {}
    if isinstance(raw_reasons, dict):
        for reason, count in raw_reasons.items():
            if isinstance(reason, str) and re.fullmatch(r"[a-z0-9_]{1,64}", reason):
                reasons[reason] = _observation_count(count)

    statuses = [state["status"] for state in robots.values()]
    durations = [state["durationSeconds"] for state in robots.values()]
    whatsapp_status = snapshot.get("whatsappStatus")
    return {
        "whatsappStatus": whatsapp_status if whatsapp_status in OBSERVATION_WHATSAPP_STATUSES else "UNAVAILABLE",
        "products": _observation_count(snapshot.get("productsToday")),
        "queuePending": _observation_count(capture.get("pending"), optional=True),
        "queueFailed": _observation_count(capture.get("failed"), optional=True),
        "accepted": _observation_count(capture.get("accepted")),
        "persisted": _observation_count(capture.get("persisted")),
        "missing": _observation_count(capture.get("missing")),
        "held": _observation_count(capture.get("held")),
        "superseded": _observation_count(capture.get("superseded")),
        "reviewPending": _observation_count(capture.get("reviewPending")),
        "coverageUnmonitored": _observation_count(coverage.get("unmonitored")),
        "catalogIssues": _observation_count(catalog.get("issues")),
        "robotErrors": int(any(status in {"ERRO", "ATRASADO"} for status in statuses)),
        "robotMaxDuration": max(durations, default=0.0),
        "robots": robots,
        "pendingReasons": reasons,
    }


def record_weekly_observation(root, snapshot, observed_at=None):
    observed_at = time.time() if observed_at is None else observed_at
    if isinstance(observed_at, bool) or not isinstance(observed_at, (int, float)) or not math.isfinite(observed_at):
        raise ValueError("O horário da amostra semanal é inválido.")
    values = _observation_snapshot(snapshot)
    with closing(database(root)) as db, db:
        window = db.execute("SELECT inicio, fim FROM observacao_semanal WHERE id=1").fetchone()
        if window is None:
            window = (observed_at, observed_at + WEEKLY_OBSERVATION_SECONDS)
            db.execute("INSERT INTO observacao_semanal(id, inicio, fim) VALUES (1, ?, ?)", window)
        if window[0] <= observed_at < window[1]:
            db.execute("""INSERT OR REPLACE INTO observacao_semanal_amostras
                (observado_em, status_whatsapp, produtos, fila_pendente, fila_falha,
                 ofertas_confirmadas, ofertas_persistidas, ofertas_ausentes, ofertas_retidas,
                 ofertas_substituidas, fontes_pendentes, cobertura_fora_radar,
                 problemas_catalogo, erros_robo, duracao_maxima_robo, robos, motivos_pendencia)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (observed_at, values["whatsappStatus"], values["products"], values["queuePending"],
                 values["queueFailed"], values["accepted"], values["persisted"], values["missing"],
                 values["held"], values["superseded"], values["reviewPending"],
                 values["coverageUnmonitored"], values["catalogIssues"], values["robotErrors"],
                 values["robotMaxDuration"], json.dumps(values["robots"], ensure_ascii=False),
                 json.dumps(values["pendingReasons"], ensure_ascii=False)))
    return weekly_observation_summary(root, observed_at)


def weekly_observation_summary(root, now=None):
    now = time.time() if now is None else now
    with closing(database(root)) as db:
        window = db.execute("SELECT inicio, fim FROM observacao_semanal WHERE id=1").fetchone()
        if window is None:
            return {"status": "AGUARDANDO", "startedAt": None, "endsAt": None, "sampleCount": 0, "days": [], "latest": None}
        start, end = window
        summary = db.execute("""SELECT COUNT(*), SUM(erros_robo), MAX(produtos),
            MAX(ofertas_confirmadas), MAX(ofertas_persistidas), MAX(ofertas_ausentes),
            MAX(ofertas_retidas), MAX(ofertas_substituidas), MAX(fontes_pendentes),
            MAX(cobertura_fora_radar), MAX(problemas_catalogo), MAX(duracao_maxima_robo)
            FROM observacao_semanal_amostras
            WHERE observado_em >= ? AND observado_em <= ? AND observado_em < ?""",
            (start, now, end)).fetchone()
        days = db.execute("""SELECT date(observado_em, 'unixepoch', 'localtime'), COUNT(*),
            SUM(erros_robo), MAX(produtos), MAX(ofertas_confirmadas), MAX(ofertas_persistidas),
            MAX(ofertas_ausentes), MAX(ofertas_retidas), MAX(fontes_pendentes),
            MAX(cobertura_fora_radar), MAX(problemas_catalogo), MAX(duracao_maxima_robo)
            FROM observacao_semanal_amostras
            WHERE observado_em >= ? AND observado_em <= ? AND observado_em < ?
            GROUP BY date(observado_em, 'unixepoch', 'localtime') ORDER BY 1""",
            (start, now, end)).fetchall()
        latest_row = db.execute("""SELECT observado_em, status_whatsapp, produtos,
            fila_pendente, fila_falha, ofertas_confirmadas, ofertas_persistidas, ofertas_ausentes,
            ofertas_retidas, ofertas_substituidas, fontes_pendentes, cobertura_fora_radar,
            problemas_catalogo, robos, motivos_pendencia
            FROM observacao_semanal_amostras WHERE observado_em >= ? AND observado_em < ?
            AND observado_em <= ? ORDER BY observado_em DESC LIMIT 1""",
            (start, end, now)).fetchone()

    def local_time(timestamp):
        return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(timestamp))

    day_fields = ("day", "samples", "robotErrorSamples", "productsTodayMax", "offersConfirmedMax",
                  "offersPersistedMax", "offersMissingMax", "offersHeldMax", "reviewPendingMax",
                  "coverageUnmonitoredMax", "catalogIssuesMax", "robotDurationMax")
    latest = None
    if latest_row:
        latest = {
            "observedAt": local_time(latest_row[0]), "whatsappStatus": latest_row[1],
            "productsToday": latest_row[2], "queuePending": latest_row[3], "queueFailed": latest_row[4],
            "accepted": latest_row[5], "persisted": latest_row[6], "missing": latest_row[7],
            "held": latest_row[8], "superseded": latest_row[9], "reviewPending": latest_row[10],
            "coverageUnmonitored": latest_row[11], "catalogIssues": latest_row[12],
            "robots": json.loads(latest_row[13]), "pendingReasons": json.loads(latest_row[14]),
        }
    return {
        "status": "CONCLUÍDA" if now >= end else "OBSERVANDO",
        "startedAt": local_time(start), "endsAt": local_time(end), "sampleCount": summary[0] or 0,
        "totals": {
            "robotErrorSamples": summary[1] or 0, "productsTodayMax": summary[2] or 0,
            "offersConfirmedMax": summary[3] or 0, "offersPersistedMax": summary[4] or 0,
            "offersMissingMax": summary[5] or 0, "offersHeldMax": summary[6] or 0,
            "offersSupersededMax": summary[7] or 0, "reviewPendingMax": summary[8] or 0,
            "coverageUnmonitoredMax": summary[9] or 0, "catalogIssuesMax": summary[10] or 0,
            "robotDurationMax": summary[11] or 0,
        },
        "days": [dict(zip(day_fields, row)) for row in days], "latest": latest,
    }


DEFAULT_BLOCKED_SUPPLIERS = (
    ("bob cell 0277", "5511977770277"),
)


def load_blocked_suppliers(db):
    rows = db.execute("SELECT nome, telefone FROM fornecedores_bloqueados").fetchall()
    combined = list(rows) + list(DEFAULT_BLOCKED_SUPPLIERS)
    names = {" ".join(str(name or "").split()).casefold() for name, _ in combined if str(name or "").strip()}
    phones = {re.sub(r"\D", "", str(phone or "")) for _, phone in combined if re.sub(r"\D", "", str(phone or ""))}
    return (names, phones)


def supplier_is_blocked(name, phone, blocked_suppliers):
    names, phones = blocked_suppliers
    name_key = " ".join(str(name or "").split()).casefold()
    phone_key = re.sub(r"\D", "", str(phone or ""))
    return name_key in names or bool(phone_key and phone_key in phones)


def block_supplier(root, name, phone=""):
    name_key = " ".join(str(name or "").split()).casefold()
    if not name_key:
        raise ValueError("O nome do fornecedor é obrigatório.")
    phone_key = re.sub(r"\D", "", str(phone or ""))
    with closing(database(root)) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO fornecedores_bloqueados(nome, telefone) VALUES (?, ?)",
            (name_key, phone_key),
        )


def _image_text_score(text, msg_timestamp):
    clear = _is_clear_ocr_text(text)
    if not clear:
        return (0, 0, 0)
    rows = parse_supplier_message(text, "OCR", "", msg_timestamp=msg_timestamp,
                                  include_non_new=True)
    lines = [clean_line(line) for line in text.splitlines()]
    positions = defaultdict(list)
    for index, line in enumerate(lines):
        positions[line].append(index)
    confirmed = 0
    for row in rows:
        valid, _, item = validate_product(dict(row), allow_seminovo=True, log_anomalies=False)
        if (valid and item and not review_quoted_price(row) and
                evidence_block(row, positions, lines, text.splitlines()) is not None):
            confirmed += 1
    return (1, confirmed, len(rows))


def image_text(db, day, key, encoded, msg_timestamp=None):
    if not IMAGE_OCR_ENABLED:
        return ""
    cached = db.execute("SELECT texto FROM transcricoes WHERE dia=? AND chave=?", (day, key)).fetchone()
    if cached and cached[0] is not None:
        return cached[0]
    try:
        image = base64.b64decode(encoded.rsplit(",", 1)[-1], validate=True)
    except (binascii.Error, ValueError):
        return ""
    candidates = []
    for mode in ("6", "11"):
        try:
            proc = subprocess.run(["tesseract", "stdin", "stdout", "-l", "por+eng", "--psm", mode],
                                  input=image, capture_output=True, timeout=12)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0 and proc.stdout.strip():
            text = proc.stdout.decode("utf-8", "replace").strip()
            if text and text not in candidates:
                candidates.append(text)
    if not candidates:
        return ""
    result = max(candidates, key=lambda text: _image_text_score(text, msg_timestamp))
    with db:
        db.execute("INSERT OR REPLACE INTO transcricoes VALUES (?,?,?)", (day, key, result))
    return result


def insert(db, msg, live=False):
    msg = dict(msg)
    has_image = bool(msg.get("hasImage") or msg.get("imageBase64"))
    msg["hasImage"] = has_image
    msg.pop("imageBase64", None)
    timestamp = msg.get("timestamp")
    if not isinstance(timestamp, (int, float)) or timestamp <= 0:
        return
    day = time.strftime("%Y-%m-%d", time.localtime(timestamp))
    identity = [msg.get(k) for k in ("remoteJid", "participantJid", "supplierPhone", "timestamp", "text")]
    identity.extend([msg.get("messageId") or "", msg.get("editKey") or "", has_image])
    key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    db.execute("INSERT OR IGNORE INTO mensagens VALUES (?,?,?)",
               (day, key, json.dumps(msg, ensure_ascii=False)))
    if live:
        db.execute("INSERT OR IGNORE INTO revisoes_ao_vivo(dia,chave) VALUES (?,?)", (day, key))
    return day, key


def message_origin(msg):
    if not msg.get("messageId"):
        return ""
    return json.dumps([msg.get("remoteJid") or "", msg.get("messageId")], ensure_ascii=False)


def message_revision(msg):
    return (msg.get("timestamp") or 0, bool(msg.get("editKey")))


def latest_message_keys(db, day, origin=None):
    latest = {}
    sql = "SELECT chave,dados FROM mensagens WHERE dia=?"
    args = [day]
    if origin:
        remote, message_id = json.loads(origin)
        sql += " AND json_extract(dados, '$.remoteJid')=? AND json_extract(dados, '$.messageId')=?"
        args += [remote, message_id]
    for key, raw in db.execute(sql + " ORDER BY rowid", args):
        msg = json.loads(raw)
        origin = message_origin(msg)
        if origin and (origin not in latest or message_revision(msg) > latest[origin][0]):
            latest[origin] = (message_revision(msg), key)
    return {origin: value[1] for origin, value in latest.items()}


def source_is_current(root, origin, timestamp, edited=False):
    if not origin:
        return True
    day = time.strftime("%Y-%m-%d", time.localtime(timestamp))
    with closing(database(root)) as db:
        key = latest_message_keys(db, day, origin).get(origin)
        if not key:
            return True
        raw = db.execute("SELECT dados FROM mensagens WHERE dia=? AND chave=?", (day, key)).fetchone()
    return (timestamp, bool(edited)) >= message_revision(json.loads(raw[0]))


def attach_message_source(items, msg):
    for item in items:
        item["mensagemOrigem"] = message_origin(msg)
        item["mensagemTimestamp"] = msg["timestamp"]
        item["mensagemEditada"] = bool(msg.get("editKey"))
    return items


def record_capture_outcomes(root, outcomes, *, full_source=False):
    rows = []
    for outcome in outcomes:
        item = outcome.get("item") or {}
        origin = item.get("mensagemOrigem")
        timestamp = item.get("mensagemTimestamp")
        if (not origin or not isinstance(timestamp, (int, float)) or
                not math.isfinite(timestamp) or timestamp <= 0):
            continue
        day = time.strftime("%Y-%m-%d", time.localtime(timestamp))
        data = {
            field: item.get(field)
            for field in ("modelo", "categoria", "capacidade", "cor", "condicao",
                          "fornecedor", "telefone", "data", "hora", "fonteCaptura")
        }
        price = item.get("preco")
        data["preco"] = price if isinstance(price, (int, float)) and math.isfinite(price) else None
        data["mensagemTimestamp"] = timestamp
        rows.append((day, origin, outcome["offerKey"], timestamp,
                     int(bool(item.get("mensagemEditada"))),
                     json.dumps(data, ensure_ascii=False, allow_nan=False),
                     outcome["status"], str(outcome.get("reason") or "")))
    if not rows:
        return
    with closing(database(root)) as db, db:
        if full_source:
            # Uma releitura integral pode corrigir a condição da mesma variante.
            # Leituras parciais dos robôs nunca invalidam os outros resultados.
            def variant(key, price):
                parts = json.loads(key)
                return (*parts[:5], *parts[6:], price)

            keys = {row[2] for row in rows}
            confirmed = {variant(row[2], json.loads(row[5])["preco"])
                         for row in rows if row[6] == "present"}
            day, origin, _, timestamp = rows[0][:4]
            old = db.execute("""SELECT oferta,dados FROM resultados_captura
                WHERE dia=? AND origem=? AND timestamp=? AND status IN ('present','missing')""",
                (day, origin, timestamp)).fetchall()
            for key, data in old:
                if key not in keys and variant(key, json.loads(data)["preco"]) in confirmed:
                    db.execute("""UPDATE resultados_captura SET status='superseded',
                        motivo='condicao_corrigida_na_releitura'
                        WHERE dia=? AND origem=? AND timestamp=? AND oferta=?""",
                        (day, origin, timestamp, key))
        db.executemany("""INSERT OR REPLACE INTO resultados_captura
            (dia, origem, oferta, timestamp, editada, dados, status, motivo)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", rows)


def mark_capture_origin_superseded(root, origin, timestamp):
    if not origin or not isinstance(timestamp, (int, float)) or not math.isfinite(timestamp):
        return
    day = time.strftime("%Y-%m-%d", time.localtime(timestamp))
    with closing(database(root)) as db, db:
        db.execute("""UPDATE resultados_captura SET status='superseded', motivo='mensagem_editada'
            WHERE dia=? AND origem=? AND timestamp<=?""", (day, origin, timestamp))


def load_capture_outcomes(root, day):
    with closing(database(root)) as db:
        rows = db.execute("""SELECT origem, oferta, timestamp, editada, dados, status, motivo
            FROM resultados_captura WHERE dia=?""", (day,)).fetchall()
    return [{
        "origin": origin,
        "offerKey": offer,
        "timestamp": timestamp,
        "edited": bool(edited),
        "item": json.loads(data),
        "status": status,
        "reason": reason,
    } for origin, offer, timestamp, edited, data, status, reason in rows]


def save_message(root, msg):
    with closing(database(root)) as db, db:
        identity = insert(db, msg, live=True)
        if identity is None:
            return None
        origin = message_origin(msg)
        if origin and latest_message_keys(db, identity[0], origin).get(origin) != identity[1]:
            return None
    live_wakeup.set()
    return identity


def import_previous_log(root):
    path = Path(root) / "ultimas_listas_brutas.json"
    if path.exists():
        with closing(database(root)) as db, db:
            for msg in json.loads(path.read_text()):
                if time.strftime("%Y-%m-%d", time.localtime(msg.get("timestamp") or 0)) == time.strftime("%Y-%m-%d"):
                    insert(db, msg)


def _is_color_line(text):
    u = str(text or "").strip().upper()
    if not u:
        return False
    if u in COLOR_ALIASES:
        return True
    if extract_colors_list(u):
        return True
    parts = [p for p in re.split(r"[\s/,|]+", u) if p]
    return bool(parts) and extract_color(u) != "-" and all(
        p in COLOR_ALIASES or p in {"TITÂNIO", "TITANIO", "TITANIUM", "PROFUNDO", "ESPACIAL", "ACINZENTADO", "ALPINO", "MENTA", "ULTRAMARINO", "SIERRA", "PACÍFICO", "PACIFICO"}
        for p in parts)


def priced_variant(line):
    amount = CURRENCY_PRICE.search(line)
    if not amount:
        bare = re.fullmatch(r"(.+?)\s*\(?\s*(?:R?\$)?\s*(" + MONEY_NUMBER + r")\s*\)?\s*(?:R?\$)?", line)
        return bool(bare and _is_color_line(bare[1]) and extract_price_from_line(line))
    label = line[:amount.start()].removesuffix("R").strip(" .-$").upper()
    return _is_color_line(label) or bool(re.fullmatch(r"\d+\s*(?:GB|TB)(?:\s+\d+\s*GB)?", label))


_SKIPPABLE_META_LINE_RE = re.compile(
    r"^(?:(?:BAT(?:ERIA|TERY)?[. :]*)?[+>]?\s*\d{1,3}\s*%[+ ]*(?:OU\s+SUPERIOR|A\s+CIMA|ACIMA)?|"
    r"\d+\s*(?:CICLOS?|CYCLES?)|"
    r"\(?\s*(?:COM\s+|C/\s*)?GARANTIA(?:\s+(?:DA\s+)?APPLE)?(?:\s+AT[EÉ]\s+[\d/]+)?\s*\)?|"
    r"(?:[\$R\s.:]|VALOR|PRE[CÇ]O|POR)+)$",
    re.I,
)


def evidence_block(row, positions, lines, raw_lines=None):
    # O parser acrescenta a condição como primeira linha. Localize no original
    # tanto o cabeçalho como o preço, sem atravessar outro produto ou parágrafo.
    context = row["contextoOriginal"].splitlines()[1:]
    if not context:
        return None
    for start in positions.get(context[0], ()):
        cursor = start
        matched = [start]
        for target in context[1:]:
            cursor += 1
            while cursor < len(lines) and lines[cursor] != target:
                skipped = lines[cursor]
                target_variant = (
                    _is_color_line(target) or priced_variant(target) or
                    extract_price_from_line(target) is not None
                )
                skipped_variant = (
                    _is_color_line(skipped.removeprefix("INDISPONIVEL ")) or priced_variant(skipped) or
                    extract_price_from_line(skipped) is not None or
                    bool(re.search(r"R?\$\s*0+(?:[.,]0+)?\b", skipped, re.I)) or
                    bool(_SKIPPABLE_META_LINE_RE.fullmatch(skipped.strip()))
                )
                prior_config = (len(matched) == 1 and context[0].upper().startswith("MACBOOK")
                                and MAC_CONFIG_LINE.fullmatch(target)
                                and (MAC_CONFIG_LINE.fullmatch(skipped) or MAC_CPU_LINE.fullmatch(skipped)
                                     or priced_variant(skipped)))
                sibling = (target_variant and skipped_variant) or prior_config
                if skipped and (not sibling or looks_like_product_header(skipped)):
                    break
                cursor += 1
            if cursor >= len(lines) or lines[cursor] != target:
                break
            matched.append(cursor)
        else:
            for i in reversed(matched):
                if extract_price_from_line(lines[i]) != row["preco"]:
                    continue
                if _evidence_color_matches(row, matched, lines, raw_lines):
                    return i
                has_text_color = any(extract_color(lines[index]) != "-" for index in matched)
                if not has_text_color:
                    for sibling in range(matched[0] + 1, len(lines)):
                        if looks_like_product_header(lines[sibling]):
                            break
                        if (extract_price_from_line(lines[sibling]) == row["preco"] and
                                _evidence_color_matches(row, [sibling], lines, raw_lines)):
                            return sibling
    return None


def _evidence_color_matches(row, matched, lines, raw_lines=None):
    expected = str(row.get("cor") or "-").strip()
    if not expected or expected == "-":
        return True
    expected = COLOR_ALIASES.get(expected.upper(), expected).upper()
    model = row.get("modelo", "")
    observed_colors = []
    for index in reversed(matched):
        color_probe = CURRENCY_PRICE.sub("", re.sub(r"(?:R\$|\$)\s*\d[\d.,]*", "", lines[index], flags=re.I)).strip()
        multi = extract_colors_list(color_probe)
        if len(multi) >= 2:
            observed_colors.extend(COLOR_ALIASES.get(c.upper(), c).upper() for c in multi)
            continue
        observed = extract_color(lines[index])
        if observed == "-" and raw_lines and index < len(raw_lines):
            observed = color_guardian.resolve_emoji_color(raw_lines[index], model) or "-"
        if observed != "-":
            observed_colors.append(COLOR_ALIASES.get(observed.upper(), observed).upper())
    return expected in observed_colors


def unread_priced_lines(lines, covered):
    """Índices de linhas com preço que nenhuma oferta cobriu (mesma regra da pendência)."""
    excluded = False
    unread = []
    for i, line in enumerate(lines):
        if excluded_power_accessory(line):
            excluded = True
        elif looks_like_product_header(line) or i in covered:
            excluded = False
        if not excluded and i not in covered and CURRENCY_PRICE.search(line):
            unread.append(i)
    return unread


_AI_HINT_RE = re.compile(
    r"\b(?:IPHONE|IPH|IP|IPAD|MACBOOK|IMAC|MAC|WATCH|AIRPODS?|AIRTAG|PENCIL|APPLE|PRO|MAX|PLUS|ULTRA)\b|"
    r"\d\s*(?:GB|G|TB|T)\b", re.I)


def ai_candidate_lines(lines, covered, unread):
    """Linhas que a IA deve olhar: as pendentes e as com preço sem R$ que parecem Apple."""
    found = set(unread)
    excluded = False
    for i, line in enumerate(lines):
        if excluded_power_accessory(line):
            excluded = True
        elif looks_like_product_header(line) or i in covered:
            excluded = False
        if (not excluded and i not in covered and i not in found
                and (_AI_HINT_RE.search(line) or re.search(r"\bIP\s?\d", line, re.I) or extract_color(line) != "-")
                and extract_price_from_line(line) is not None):
            found.add(i)
    return sorted(found)


def review_message(db, day, message_id, msg, offer_key, stats, pending, blocked_suppliers=None, mac_checks=None):
    if blocked_suppliers is None:
        blocked_suppliers = load_blocked_suppliers(db)
    if supplier_is_blocked(msg.get("supplierName"), msg.get("supplierPhone"), blocked_suppliers):
        stats["fornecedores_bloqueados"] += 1
        return {}
    offers = {}
    sources = []
    has_image = bool(msg.get("hasImage") or msg.get("imageBase64"))
    text = (msg.get("text") or "").strip()
    if text:
        sources.append(("legenda" if has_image else "lista", text))
    if has_image:
        stats["mensagens_com_imagem"] += 1
        pending.append([message_id, None, "", "leitura_de_imagem_desativada", "imagem"])
    for source, text in sources:
        stats["leituras_" + source] += 1
        rows = parse_supplier_message(text, msg["supplierName"], msg["supplierPhone"],
                                      msg.get("groupName") or msg.get("pushName", ""),
                                      msg_timestamp=msg["timestamp"],
                                      include_non_new=msg.get("includeNonNew", True), _gemini_retry=True)
        if source == "imagem" and not rows:
            pending.append([message_id, None, "", "imagem_sem_cotacao_confirmada_no_texto", source])
        raw_lines = text.splitlines()
        lines = [clean_line(l) for l in raw_lines]
        positions = defaultdict(list)
        for i, line in enumerate(lines):
            positions[line].append(i)
        covered = set()
        mac_by_line = defaultdict(list)
        def handle_row(row):
            index = evidence_block(row, positions, lines, raw_lines)
            ok, reason, item = validate_product(dict(row), allow_seminovo=True, log_anomalies=False)
            issue = review_quoted_price(row) or (reason if not ok else "")
            if ok and apple_reference.model_status(item["modelo"]) is False:
                issue = "modelo_sem_confirmacao"
            if index is None:
                issue = issue or "vinculo_com_a_mensagem_inconclusivo"
            else:
                covered.add(index)
                if re.match(r"^(?:MACBOOK|IMAC|MAC MINI|MAC STUDIO)\b", row["modelo"], re.I):
                    mac_by_line[index].append((row, item, issue))
            key = offer_key(item or row)
            if item:
                item["fonteCaptura"] = source
            if issue:
                stats["ofertas_pendentes"] += 1
                pending.append([message_id, index, row["modelo"], issue, source])
            if key in offers:
                previous = offers[key]
                if previous is None:
                    return
                if previous["preco"] != row["preco"]:
                    stats["conflitos_de_preco"] += 1
                    pending.append([message_id, index, row["modelo"], "precos_divergentes_na_mensagem", source])
                    issue = True
            offers[key] = None if issue else item

        for row in attach_message_source(rows, msg):
            handle_row(row)
        category_rows, category_failures = ai_line_reader.read_categories(
            msg["supplierName"], msg["supplierPhone"], msg.get("groupName") or msg.get("pushName", ""),
            lines, raw_lines, msg["timestamp"], message_id,
        )
        for row, _line_index in category_rows:
            attached = attach_message_source([row], msg)
            for category_row in attached:
                key = offer_key(category_row)
                previous = offers.get(key)
                if previous and previous["preco"] == category_row["preco"]:
                    continue
                handle_row(category_row)
                stats["ia_categorias_ofertas"] += 1
        stats["ia_categorias_falhas"] += len(category_failures)
        ai_ignored = set()
        unread = unread_priced_lines(lines, covered)
        candidates = ai_candidate_lines(lines, covered, unread)
        if candidates:
            extras, ai_ignored = ai_line_reader.read_lines(
                msg["supplierName"], msg["supplierPhone"], msg.get("groupName") or msg.get("pushName", ""),
                lines, raw_lines, candidates, msg["timestamp"])
            ai_ignored &= set(unread)
            attach_message_source([r for r, _ in extras], msg)
            for row, _line_index in extras:
                handle_row(row)
                stats["ia_linhas_lidas"] += 1
            stats["ia_linhas_ignoradas_nao_apple"] += len(ai_ignored)
        mac_header = ""
        model_specs = ""
        capacity = "-"
        color_lines = []
        excluded_block = False
        for i, line in enumerate(lines):
            if re.match(r"^(?:MAC\s?BOOK|MAC (?:AIR|PRO|NEO)|IMAC|MAC MINI|MAC STUDIO)\b", line, re.I):
                header_index = i
                mac_header = line
                model_specs = ""
                capacity = mac_mini_capacity(line)
                color_lines = []
            elif looks_like_product_header(line) or re.fullmatch(r"[-━─=]{3,}", raw_lines[i].strip()):
                mac_header = ""
            elif mac_header and (MAC_CONFIG_LINE.fullmatch(line) or MAC_INLINE_SPEC.fullmatch(line)):
                model_specs = line
                capacity = mac_mini_capacity(line)
                color_lines = []
            price = extract_price_from_line(line) if mac_header else None
            if mac_header and extract_colors_list(line):
                color_lines.extend(extract_colors_list(line))
            if mac_header and price and (CURRENCY_PRICE.search(line) or priced_variant(line)
                    or re.fullmatch(MONEY_NUMBER, line)):
                label = re.sub(r"(?:R?\$\s*)?" + MONEY_NUMBER + r"\s*$", "", line).strip()
                colors = extract_colors_list(label) or color_lines or [None]
                color_lines = []
                expected_model = normalize_model_name(mac_header + " " + model_specs + (" MAXCHIP" if re.search(r"\bMAXCHIP\b", line, re.I) else ""))
                unmatched = False
                for color in dict.fromkeys(colors):
                    matches = [(row, item, issue) for row, item, issue in mac_by_line[i]
                               if row["preco"] == price and (not color or row["cor"] == color)
                               and (not expected_model or row["modelo"] == expected_model)
                               and ("/" not in capacity or row["capacidade"] == capacity)]
                    unmatched |= not matches
                    if mac_checks is not None:
                        match = next((m for m in matches if not m[2]), matches[0] if matches else None)
                        mac_checks.append(dict(message=message_id, start=header_index+1, supplier=msg["supplierName"], timestamp=msg["timestamp"],
                            origin=message_origin(msg), model=mac_header[:120], capacity=capacity,
                            color=color, price=price, line=i+1, quote=raw_lines[i].strip()[:160],
                            context=[f"L{j+1} · {raw_lines[j].strip()[:120]}"
                                     for j in range(max(header_index, i-4), i)
                                     if raw_lines[j].strip()] if not match or match[2] else [],
                            reason=match[2] if match else "variante_mac_a_conferir",
                            key=json.dumps(offer_key(match[1] or match[0]), ensure_ascii=False) if match else None))
                if unmatched:
                    pending.append([message_id, i, mac_header, "variante_mac_a_conferir", source])
                    stats["variantes_mac_a_conferir"] += 1
            if excluded_power_accessory(line):
                excluded_block = True
            elif looks_like_product_header(line) or i in covered:
                excluded_block = False
            if not excluded_block and i not in covered and i not in ai_ignored and CURRENCY_PRICE.search(line):
                stats["linhas_com_preco_a_conferir"] += 1
                pending.append([message_id, i, "", "linha_com_preco_a_conferir", source])
    return offers


def media_offers(root, identity, msg, offer_key):
    with closing(database(root)) as db:
        offers = review_message(db, *identity, msg, offer_key, Counter(), [])
    return [item for item in offers.values() if item]


def run(root, offer_key, apply, *, live=False, pace=0):
    day = time.strftime("%Y-%m-%d")
    stats = Counter()
    latest = {}
    pending = []
    mac_checks = []
    with closing(database(root)) as db:
        blocked_suppliers = load_blocked_suppliers(db)
        if live:
            keys = db.execute("""SELECT chave FROM revisoes_ao_vivo
                WHERE dia=? AND concluida IS NULL ORDER BY rowid LIMIT 8""", (day,)).fetchall()
            if not keys:
                return
        else:
            with db:
                db.execute("DELETE FROM mensagens WHERE dia < ?", (day,))
                db.execute("DELETE FROM transcricoes WHERE dia < ?", (day,))
                db.execute("DELETE FROM revisoes_ao_vivo WHERE dia < ?", (day,))
                db.execute("DELETE FROM resultados_captura WHERE dia < ?", (day,))
            keys = db.execute("SELECT chave FROM mensagens WHERE dia=?", (day,)).fetchall()
        current_keys = latest_message_keys(db, day)
        for (message_id,) in keys:
            if pace:
                time.sleep(pace)
            raw = db.execute("SELECT dados FROM mensagens WHERE dia=? AND chave=?", (day, message_id)).fetchone()[0]
            if time.strftime("%Y-%m-%d") != day:
                return
            msg = json.loads(raw)
            origin = message_origin(msg)
            if origin and current_keys.get(origin) != message_id:
                continue
            stats["mensagens_relidas"] += 1
            offers = review_message(db, day, message_id, msg, offer_key, stats, pending,
                                    blocked_suppliers, mac_checks)
            ts = msg["timestamp"]
            for key, item in offers.items():
                if key not in latest or ts > latest[key][0]:
                    latest[key] = (ts, item)
                elif ts == latest[key][0]:
                    previous = latest[key][1]
                    if not item or (previous and previous["preco"] != item["preco"]):
                        latest[key] = (ts, None)
    if time.strftime("%Y-%m-%d") != day:
        return
    candidates = [item for _, item in latest.values() if item]
    stats["ofertas_confirmadas"] = len(candidates)
    stats["atualizacoes"] = apply(candidates)
    if live:
        with closing(database(root)) as db, db:
            db.executemany("UPDATE revisoes_ao_vivo SET concluida=? WHERE dia=? AND chave=?",
                           [(time.strftime("%H:%M:%S"), day, key) for key, in keys])
    return {"dia": day, "concluida": time.strftime("%H:%M:%S"), **stats, "pendencias": pending, "macChecks": mac_checks}
