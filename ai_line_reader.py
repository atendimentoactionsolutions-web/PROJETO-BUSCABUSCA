"""Leitor de linhas por IA (Gemini) — só para linhas com preço que o parser não leu.

Princípios (AGENTS.md, "na dúvida descarta"):
- A IA nunca decide preço, condição nem evidência. Ela só diz se a linha é um produto
  Apple e, se for, devolve "modelo capacidade cor" em uma linha.
- Quem monta a oferta é o parser normal (mesmos nomes canônicos e validações).
- O preço vem SEMPRE da linha original; modelo, capacidade, variante e cor precisam
  aparecer no texto original do fornecedor, e a evidência gravada é o texto original.
- Linhas sem nenhuma palavra Apple que a IA marque como não-Apple deixam de poluir a
  lista de pendências ("não lida"), mas ficam registradas no log para auditoria.
- Cache por dia, teto de chamadas e lote por chamada evitam custo e lentidão.
"""
import hashlib
import json
import os
import re
import threading
import time

import parser_listas as parser

AI_ENABLED = os.environ.get("BUSCABUSCA_AI_LINE_READER", "1") != "0"
MAX_CALLS_PER_DAY = int(os.environ.get("BUSCABUSCA_AI_MAX_CALLS_PER_DAY", "400"))
MAX_CALLS_PER_RUN = 6
BATCH_SIZE = 12
LOG_LIMIT = 300

_lock = threading.Lock()
_state = {"day": "", "dir": "", "cache": {}, "calls": 0, "log": [], "loaded": False}
_run = {"calls": 0}

APPLE_WORDS = re.compile(
    r"\b(?:IPHONE|IPH|IP|IPAD|MACBOOK|MAC|IMAC|MINI|STUDIO|WATCH|AIRPODS?|AIRTAG|APPLE|PENCIL|"
    r"MAGIC|AIR|PRO|MAX|PLUS|ULTRA|SE|M[1-9]|S\d{1,2}|TV|HOMEPOD|VISION)\b", re.I)
STRICT_APPLE_WORDS = re.compile(
    r"\b(?:IPHONE|IPH|IP\s?\d+|IPAD|MACBOOK|IMAC|MAC\s?MINI|MAC\s?STUDIO|APPLE|AIRPODS?|AIRTAG|PENCIL|"
    r"MAGIC\s+(?:KEYBOARD|MOUSE|TRACKPAD)|HOMEPOD|VISION\s?PRO)\b", re.I)
CONDITION_HEADER = re.compile(
    r"LACRAD|\bNOV[OA]S?\b|SEMI\s?-?NOV|USAD|\bCPO\b|ATIVAD|DESLACR|\bASIS\b|\bHSO\b|OPEN\s?BOX", re.I)
NOT_NEW_MARK = re.compile(r"SEMI\s?-?NOV|USAD|ATIVAD|DESLACR|\bASIS\b|\bHSO\b|OPEN\s?BOX|\bCPO\b", re.I)
VARIANT_WORDS = ("PRO", "MAX", "PLUS", "AIR", "MINI", "ULTRA", "SE")


def _folder():
    return os.environ.get("BUSCABUSCA_AI_DIR") or os.path.dirname(os.path.abspath(__file__))


def _paths():
    base = _folder()
    return os.path.join(base, "ia_leitura_cache.json"), os.path.join(base, "ia_leitura_log.json")


def _load():
    day = time.strftime("%Y-%m-%d")
    folder = _folder()
    if _state["loaded"] and _state["day"] == day and _state["dir"] == folder:
        return
    cache_file, log_file = _paths()
    _state.update(day=day, dir=folder, cache={}, calls=0, log=[], loaded=True)
    try:
        with open(cache_file, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("day") == day:
            _state["cache"] = data.get("entries", {})
            _state["calls"] = int(data.get("calls", 0))
    except (OSError, ValueError):
        pass
    try:
        with open(log_file, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("day") == day:
            _state["log"] = data.get("decisions", [])
    except (OSError, ValueError):
        pass


def _save():
    cache_file, log_file = _paths()
    for path, payload in (
        (cache_file, {"day": _state["day"], "calls": _state["calls"], "entries": _state["cache"]}),
        (log_file, {"day": _state["day"], "decisions": _state["log"][-LOG_LIMIT:]}),
    ):
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError:
            pass


def begin_run():
    _run["calls"] = 0


def status():
    """Leitura sem bloquear: a revisão pode estar chamando a IA com o lock preso."""
    got = _lock.acquire(timeout=0.3)
    try:
        if got:
            _load()
        decisions = list(_state["log"])
        return {
            "busy": not got,
            "enabled": AI_ENABLED and bool(os.environ.get("GEMINI_API_KEY", "").strip()),
            "day": _state["day"],
            "callsToday": _state["calls"],
            "callLimit": MAX_CALLS_PER_DAY,
            "cachedLines": len(_state["cache"]),
            "accepted": sum(1 for d in decisions if d.get("outcome") == "aceita"),
            "ignoredNonApple": sum(1 for d in decisions if d.get("outcome") == "nao_apple"),
            "rejected": sum(1 for d in decisions if d.get("outcome") == "rejeitada"),
            "recent": decisions[-8:],
        }
    finally:
        if got:
            _lock.release()


def _key(supplier, context, line):
    raw = json.dumps([supplier, context, line], ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def _prompt(batch):
    items = [{"i": b["index"], "contexto": b["context"], "linha": b["line"]} for b in batch]
    return (
        "Você lê linhas de listas de preço de fornecedores brasileiros de eletrônicos.\n"
        "Para cada item, diga se a LINHA é um produto Apple (iPhone, iPad, MacBook, iMac, Mac mini, "
        "Apple Watch, AirPods, AirTag, Pencil, Magic Keyboard/Mouse, Apple TV) ou outra coisa.\n"
        "REGRAS:\n"
        "1. Responda APENAS um JSON: [{\"i\": n, \"tipo\": \"APPLE\"|\"NAO_APPLE\"|\"INCERTO\", \"produto\": \"...\"}].\n"
        "2. Em \"produto\" (somente para APPLE) escreva UMA linha: modelo + capacidade/RAM/SSD/tamanho + cor, "
        "usando SOMENTE informações escritas na linha ou no contexto. Nunca invente cor, capacidade ou modelo. "
        "NÃO inclua preço nem condição.\n"
        "3. Marcas parecidas, réplicas, 'primeira linha', cabos, fontes, capas, JBL, Samsung, Xiaomi, Realme etc. "
        "são NAO_APPLE. Na dúvida use INCERTO.\n"
        "ITENS:\n" + json.dumps(items, ensure_ascii=False)
    )


def _parse_answer(raw):
    match = re.search(r"\[.*\]", raw or "", re.S)
    if not match:
        return {}
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return {}
    answers = {}
    for item in data if isinstance(data, list) else []:
        if isinstance(item, dict) and isinstance(item.get("i"), int):
            kind = str(item.get("tipo") or "").upper()
            if kind in ("APPLE", "NAO_APPLE", "INCERTO"):
                answers[item["i"]] = {"tipo": kind, "produto": str(item.get("produto") or "").strip()[:120]}
    return answers


def _norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _condition_line(lines, index):
    for j in range(index, max(-1, index - 60), -1):
        line = lines[j]
        if len(line) <= 60 and CONDITION_HEADER.search(line) and not parser.CURRENCY_PRICE.search(line):
            return line
    return ""


def _block(lines, index):
    start = index
    while start > index - 3 and start - 1 >= 0:
        previous = lines[start - 1]
        if not previous.strip() or parser.CURRENCY_PRICE.search(previous):
            break
        start -= 1
    return list(range(start, index + 1))


def _number_present(number, text):
    return re.search(r"(?<!\d)" + re.escape(number) + r"(?!\d)", text) is not None


def _verified(row, block_text):
    """O que a IA escreveu precisa estar no texto original do fornecedor."""
    upper = block_text.upper()
    model = str(row.get("modelo") or "").upper()
    for number in re.findall(r"\d+", model):
        if not _number_present(number, upper):
            return False
    words_model = set(re.findall(r"[A-Z]+", model))
    words_text = set(re.findall(r"[A-Z]+", upper))
    for word in VARIANT_WORDS:
        if (word in words_model) != (word in words_text):
            return False
    color = str(row.get("cor") or "-").upper()
    if color not in ("", "-"):
        observed = set()
        for line in block_text.splitlines():
            probe = parser.CURRENCY_PRICE.sub("", line)
            names = list(parser.extract_colors_list(probe)) + [parser.extract_color(line)]
            for name in names:
                if name and name != "-":
                    observed.add(parser.COLOR_ALIASES.get(name.upper(), name).upper())
        if parser.COLOR_ALIASES.get(color, color).upper() not in observed:
            return False
    capacity = str(row.get("capacidade") or "-")
    if capacity not in ("", "-"):
        for number in re.findall(r"\d+", capacity):
            if not _number_present(number, upper):
                return False
    return True


def read_lines(supplier, phone, group, lines, raw_lines, indices, msg_timestamp, covered=()):
    """Retorna (linhas_extras, ignoradas): linhas_extras = [(row, índice)], ignoradas = {índices}."""
    extras, ignored = [], set()
    if not AI_ENABLED or not indices or not os.environ.get("GEMINI_API_KEY", "").strip():
        return extras, ignored

    with _lock:
        _load()
        pending, answers = [], {}
        for index in indices:
            line = lines[index]
            context = [_norm(lines[j]) for j in range(max(0, index - 3), index) if lines[j].strip()]
            key = _key(supplier, context, _norm(line))
            cached = _state["cache"].get(key)
            if cached is not None:
                answers[index] = cached
            else:
                pending.append({"index": index, "line": _norm(line), "context": context, "key": key})
        def priority(item):
            text = " ".join(item["context"] + [item["line"]])
            return 0 if APPLE_WORDS.search(text) or re.search(r"\d\s*(?:GB|G|TB|T)\b", text, re.I) else 1
        pending.sort(key=priority)
        for start in range(0, len(pending), BATCH_SIZE):
            if _run["calls"] >= MAX_CALLS_PER_RUN or _state["calls"] >= MAX_CALLS_PER_DAY:
                break
            batch = pending[start:start + BATCH_SIZE]
            _run["calls"] += 1
            _state["calls"] += 1
            reply = _call(_prompt(batch))
            parsed = _parse_answer(reply)
            for item in batch:
                answer = parsed.get(item["index"])
                if answer is None:
                    continue
                _state["cache"][item["key"]] = answer
                answers[item["index"]] = answer
            _save()

        for index, answer in answers.items():
            line = lines[index]
            kind = answer.get("tipo")
            block_idx = _block(lines, index)
            block_lines = [lines[j] for j in block_idx]
            block_text = "\n".join(block_lines)
            entry = {"hora": time.strftime("%H:%M:%S"), "fornecedor": supplier, "linha": _norm(line)[:140],
                     "tipo": kind, "produto": answer.get("produto", "")}
            if kind == "NAO_APPLE":
                if STRICT_APPLE_WORDS.search(block_text) or any(
                        STRICT_APPLE_WORDS.search(lines[j]) for j in range(max(0, index - 3), index + 1)):
                    entry["outcome"] = "mantida_pendente"
                else:
                    entry["outcome"] = "nao_apple"
                    ignored.add(index)
            elif kind == "APPLE" and answer.get("produto"):
                row = _build_row(supplier, phone, group, lines, index, block_idx, block_text,
                                 answer["produto"], msg_timestamp)
                if row:
                    entry["outcome"] = "aceita"
                    extras.append((row, index))
                else:
                    entry["outcome"] = "rejeitada"
            else:
                entry["outcome"] = "incerta"
            if not any(d.get("linha") == entry["linha"] and d.get("fornecedor") == supplier
                       and d.get("outcome") == entry["outcome"] for d in _state["log"][-80:]):
                _state["log"].append(entry)
        _save()
    return extras, ignored


def _call(prompt):
    return parser.call_gemini_api(prompt)


def _build_row(supplier, phone, group, lines, index, block_idx, block_text, product, msg_timestamp):
    from price_guardian import NON_ORIGINAL_RE

    if parser.NON_ORIGINAL.search(block_text) or NON_ORIGINAL_RE.search(block_text):
        return None
    price = parser.extract_price_from_line(lines[index])
    if price is None or price <= 0:
        return None
    condition = _condition_line(lines, index)
    synthetic = "\n".join(p for p in (condition, f"{product} R$ {price:.2f}".replace(".", ",")) if p)
    try:
        rows = parser.parse_supplier_message(
            synthetic, supplier, phone, group, msg_timestamp=msg_timestamp,
            include_non_new=True, _gemini_retry=False)
    except Exception:
        return None
    if len(rows) != 1:
        return None
    row = dict(rows[0])
    if row.get("preco") != price or not _verified(row, block_text):
        return None
    if row.get("condicao") == "Novo / Lacrado" and NOT_NEW_MARK.search(block_text + "\n" + condition):
        return None
    # A evidência gravada é o texto original do fornecedor, nunca o texto da IA.
    original = [lines[j] for j in block_idx]
    row["contextoOriginal"] = "\n".join([row.get("condicao") or "Condição não informada"] + original)
    row["linhaOriginal"] = "\n".join(original)
    row["lidoPorIA"] = True
    return row
