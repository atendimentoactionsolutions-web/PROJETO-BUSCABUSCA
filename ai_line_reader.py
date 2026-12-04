"""Leitura de listas de fornecedores por categoria e recuperação de linhas via Gemini.

Princípios (AGENTS.md, "na dúvida descarta"):
- Uma análise por categoria detectada recebe a lista inteira, sem truncar a quantidade de produtos.
- A IA nunca decide preço, condição nem evidência. Ela só identifica os índices de evidência
  original e devolve "modelo capacidade cor" em uma linha.
- Quem monta a oferta é o parser normal (mesmos nomes canônicos e validações).
- O preço vem SEMPRE da linha original; modelo, capacidade, variante e cor precisam
  aparecer no texto original do fornecedor, e a evidência gravada é o texto original.
- Linhas sem nenhuma palavra Apple que a IA marque como não-Apple deixam de poluir a
  lista de pendências ("não lida"), mas ficam registradas no log para auditoria.
- Cache por versão da mensagem evita chamadas duplicadas; lotes do leitor de linhas não têm
  teto de chamadas por revisão.
"""
import hashlib
import json
import os
import re
import threading
import time

import parser_listas as parser

AI_ENABLED = os.environ.get("BUSCABUSCA_AI_LINE_READER", "1") != "0"
BATCH_SIZE = 12
LOG_LIMIT = 300

_lock = threading.Lock()
_state = {"day": "", "dir": "", "cache": {}, "calls": 0, "log": [], "loaded": False}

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
CATEGORY_HINTS = (
    ("iphone", re.compile(r"\b(?:IPHONE|IPH\s*\d|IP\s*\d|CEL(?:ULAR)?\s+\d{1,2}|DUO)\b", re.I)),
    ("ipad", re.compile(r"\bIPAD\b", re.I)),
    ("macbook", re.compile(r"\b(?:MAC\s*BOOK|MAC\s+(?:AIR|PRO|NEO))\b", re.I)),
    ("mac_mini", re.compile(r"\bMAC\s*MINI\b", re.I)),
    ("imac", re.compile(r"\bIMAC\b", re.I)),
    ("mac_studio", re.compile(r"\bMAC\s*STUDIO\b", re.I)),
    ("watch", re.compile(r"\b(?:APPLE\s+)?WATCH\b|\b(?:S\d{1,2}|SE\s*[1-9]|ULTRA\s*[1-9])\s*\d{2}\s*MM\b", re.I)),
    ("airpods", re.compile(r"\bAIR\s*PODS?|EARPODS\b", re.I)),
    ("accessories", re.compile(
        r"\b(?:AIRTAG|AIR\s*TAG|APPLE\s+PENCIL|PENCIL\s+(?:PRO|USB)|"
        r"MAGIC\s+(?:KEYBOARD|MOUSE|TRACKPAD)|SMART\s+KEYBOARD|APPLE\s+TV|"
        r"CABO\s+(?:USB|LIGHTNING|ORIGINAL)|FONTE\s+APPLE)\b", re.I)),
)
CATEGORY_EVIDENCE = dict(CATEGORY_HINTS)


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
            "callLimit": None,
            "cachedLines": len(_state["cache"]),
            "categoryAnalyses": sum(1 for d in decisions if d.get("kind") == "category"),
            "categoryFailures": sum(1 for d in decisions if d.get("kind") == "category" and d.get("outcome") == "falha"),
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


def _category_prompt(category, raw_lines):
    labels = {
        "iphone": "iPhones, incluindo variantes e condição Novo/CPO/Seminovo",
        "ipad": "iPad Pro, Air, mini e modelos base",
        "macbook": "MacBook Air, Pro e Neo",
        "mac_mini": "Mac mini",
        "imac": "iMac",
        "mac_studio": "Mac Studio",
        "watch": "Apple Watch, incluindo SE e Ultra",
        "airpods": "AirPods e EarPods",
        "accessories": "acessórios Apple, como AirTag, Pencil, teclados, mouse, Apple TV, cabos e fontes Apple",
    }
    source_lines = [{"i": index, "text": line} for index, line in enumerate(raw_lines)]
    return (
        "Você extrai ofertas de uma lista de fornecedor brasileiro de produtos Apple.\n"
        f"CATEGORIA: {labels[category]}.\n"
        "Leia a lista completa abaixo e retorne TODAS as ofertas desta categoria, sem resumir, "
        "sem limitar a quantidade de produtos e sem misturar outras categorias.\n"
        "Cada variante/cor/preço deve ser uma oferta separada. Quando houver preço compartilhado, "
        "use o índice da linha de preço e cite também a linha da variante.\n"
        "Não invente modelo, configuração, cor ou preço. Use como evidência somente índices de linhas "
        "existentes no texto recebido. O preço e a condição serão lidos e validados pelo sistema, "
        "não os inclua no campo produto.\n"
        "Responda APENAS JSON no formato "
        "{\"items\":[{\"price_line\":0,\"evidence_lines\":[0,1],\"product\":\"MODELO CONFIGURAÇÃO COR\"}]}. "
        "Se não houver ofertas legíveis desta categoria, responda {\"items\":[]}.\n"
        "LISTA COMPLETA (índices começam em zero):\n"
        + json.dumps(source_lines, ensure_ascii=False)
    )


def _parse_category_answer(raw):
    start = (raw or "").find("{")
    if start < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(raw[start:])
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None
    items = []
    for item in data["items"]:
        if (not isinstance(item, dict) or type(item.get("price_line")) is not int
                or not isinstance(item.get("evidence_lines"), list)
                or not isinstance(item.get("product"), str) or not item["product"].strip()
                or any(type(index) is not int for index in item["evidence_lines"])):
            return None
        items.append({
            "price_line": item["price_line"],
            "evidence_lines": item["evidence_lines"],
            "product": item["product"].strip(),
        })
    return items


def _category_key(message_id, supplier, category, raw_lines):
    identity = [message_id, supplier, category] if message_id else [supplier, category, raw_lines]
    raw = json.dumps(identity, ensure_ascii=False)
    return "category:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _detected_categories(lines):
    if not any(parser.extract_price_from_line(line) is not None for line in lines):
        return []
    text = "\n".join(lines)
    return [category for category, pattern in CATEGORY_HINTS if pattern.search(text)]


def _valid_category_evidence(category, item, lines):
    price_index = item["price_line"]
    indices = sorted(set(item["evidence_lines"]))
    if (price_index < 0 or price_index >= len(lines) or price_index not in indices
            or any(index < 0 or index >= len(lines) for index in indices)):
        return None
    if parser.extract_price_from_line(lines[price_index]) is None:
        return None
    if any(index != price_index and parser.extract_price_from_line(lines[index]) is not None for index in indices):
        return None
    block_text = "\n".join(lines[index] for index in indices)
    if not CATEGORY_EVIDENCE[category].search(block_text):
        return None
    return indices, block_text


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


def _is_category_model(row, category):
    model = str(row.get("modelo") or "").upper()
    if category == "iphone":
        return "IPHONE" in model
    if category == "ipad":
        return "IPAD" in model
    if category == "macbook":
        return model.startswith("MACBOOK")
    if category == "mac_mini":
        return model.startswith("MAC MINI")
    if category == "imac":
        return model.startswith("IMAC")
    if category == "mac_studio":
        return model.startswith("MAC STUDIO")
    if category == "watch":
        return "WATCH" in model
    if category == "airpods":
        return model.startswith(("AIRPODS", "EARPODS"))
    return row.get("categoria") == "Acessórios Apple"


def read_categories(supplier, phone, group, lines, raw_lines, msg_timestamp, message_id=""):
    """Analisa a lista completa uma vez por categoria detectada; ofertas continuam ancoradas no original."""
    extras, failures = [], set()
    if not AI_ENABLED or not os.environ.get("GEMINI_API_KEY", "").strip():
        return extras, failures

    categories = _detected_categories(raw_lines)
    if not categories:
        return extras, failures

    seen_offers = set()
    with _lock:
        _load()
        for category in categories:
            key = _category_key(message_id, supplier, category, raw_lines)
            cached = _state["cache"].get(key)
            if cached is not None and "error" in cached and time.time() - float(cached.get("at") or 0) >= 600:
                cached = None
            if cached is None:
                _state["calls"] += 1
                try:
                    reply = _call(_category_prompt(category, raw_lines))
                    items = _parse_category_answer(reply)
                    cached = {"items": items} if items is not None else {"error": "resposta_json_invalida", "at": time.time()}
                except Exception as exc:
                    cached = {"error": "erro_api_" + type(exc).__name__, "at": time.time()}
                _state["cache"][key] = cached

            if "error" in cached:
                failures.add(category)
                if not any(d.get("kind") == "category" and d.get("key") == key for d in _state["log"]):
                    _state["log"].append({
                        "kind": "category", "key": key, "hora": time.strftime("%H:%M:%S"),
                        "fornecedor": supplier, "categoria": category, "outcome": "falha",
                        "error": cached["error"],
                    })
                _save()
                continue

            accepted = rejected = 0
            for item in cached["items"]:
                evidence = _valid_category_evidence(category, item, lines)
                if evidence is None:
                    rejected += 1
                    continue
                indices, block_text = evidence
                price_index = item["price_line"]
                row = _build_row(
                    supplier, phone, group, lines, price_index, indices, block_text,
                    item["product"], msg_timestamp, raw_lines=raw_lines,
                )
                if not row or not _is_category_model(row, category):
                    rejected += 1
                    continue
                identity = (
                    row.get("modelo"), row.get("capacidade"), row.get("cor"),
                    row.get("condicao"), row.get("preco"),
                )
                if identity in seen_offers:
                    continue
                seen_offers.add(identity)
                extras.append((row, price_index))
                accepted += 1

            if not any(d.get("kind") == "category" and d.get("key") == key for d in _state["log"]):
                _state["log"].append({
                    "kind": "category", "key": key, "hora": time.strftime("%H:%M:%S"),
                    "fornecedor": supplier, "categoria": category,
                    "outcome": "analisada", "offers": accepted, "rejected": rejected,
                })
            _save()
    return extras, failures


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
            batch = pending[start:start + BATCH_SIZE]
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
                                 answer["produto"], msg_timestamp, raw_lines=raw_lines)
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


def _build_row(supplier, phone, group, lines, index, block_idx, block_text, product, msg_timestamp, raw_lines=None):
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
    source = [
        raw_lines[j] if raw_lines is not None and j < len(raw_lines) else lines[j]
        for j in block_idx
    ]
    row["contextoOriginal"] = "\n".join([row.get("condicao") or "Condição não informada"] + original)
    row["linhaOriginal"] = "\n".join(source)
    row["lidoPorIA"] = True
    return row
