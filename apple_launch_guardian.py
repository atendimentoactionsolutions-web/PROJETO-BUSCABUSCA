"""
Robô Radar de Lançamentos Apple (apple_launch_guardian.py).

Responsabilidades:
1. Monitorar continuamente fontes oficiais da Apple:
   - Guias oficiais de identificação (`support.apple.com` via `apple_reference`)
   - Apple Newsroom RSS oficial (`https://www.apple.com/newsroom/rss-feed.rss`, com cache de 2h)
2. Analisar qualquer modelo Apple novo/pendente encontrado nas listas dos fornecedores
   (`modelos_pendentes_apple.json`), verificando se de fato se trata de um lançamento
   oficial da Apple (via guias oficiais, Newsroom RSS e validação estrita via Gemini IA).
3. Quando confirmado como lançamento real:
   - Registra o modelo em `lancamentos_apple.json` (desbloqueando `apple_reference.model_status`)
   - Registra cores oficiais aprendidas no `color_guardian` quando disponíveis
   - Libera as ofertas pendentes para criar automaticamente o novo card no catálogo.
4. Quando NÃO se trata de lançamento real (erro de digitação, tamanho inexistente, rumor):
   - Bloqueia a criação do card e registra o motivo na auditoria do robô.
"""
import html
import json
import os
import re
import tempfile
import threading
import time
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET

import apple_reference

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_LAUNCHES_FILE = os.path.join(BASE_DIR, "lancamentos_apple.json")
DEFAULT_AUDIT_FILE = os.path.join(BASE_DIR, "ultima_auditoria_lancamentos.json")

NEWSROOM_RSS_URL = "https://www.apple.com/newsroom/rss-feed.rss"
NEWSROOM_CACHE_TTL_SECONDS = 7200  # 2 horas
CANDIDATE_RECHECK_TTL_SECONDS = 86400  # 24 horas para candidatos não confirmados
MAX_NEWSROOM_ITEMS = 80
AI_MIN_CONFIDENCE = 0.85

_state_lock = threading.RLock()

_APPLE_FAMILIES = (
    "IPHONE",
    "MACBOOK PRO",
    "MACBOOK AIR",
    "MACBOOK NEO",
    "MACBOOK",
    "MAC MINI",
    "MAC STUDIO",
    "MAC PRO",
    "IMAC",
    "IPAD PRO",
    "IPAD AIR",
    "IPAD MINI",
    "IPAD",
    "APPLE WATCH",
    "AIRPODS",
    "APPLE TV",
    "VISION PRO",
    "HOMEPOD",
    "AIRTAG",
    "APPLE PENCIL",
)

_LAUNCH_CONTEXT_RE = re.compile(
    r"\b(?:INTRODUCES?|UNVEILS?|ANNOUNCES?|DEBUTS?|LAUNCHES?|NEW\s+GENERATION|"
    r"ALL\s+NEW|POWERED\s+BY|FEATURING|NOW\s+AVAILABLE|PRE\s*ORDER|NEXT\s+GENERATION|"
    r"WITH\s+M\d|WITH\s+A\d+)\b",
    re.I,
)


def _launches_file(path=None):
    if path:
        return str(path)
    return os.environ.get("BUSCABUSCA_APPLE_LAUNCHES_FILE") or DEFAULT_LAUNCHES_FILE


def _audit_file(path=None):
    if path:
        return str(path)
    return os.environ.get("BUSCABUSCA_APPLE_LAUNCH_AUDIT_FILE") or DEFAULT_AUDIT_FILE


def _norm(text):
    value = unicodedata.normalize("NFKD", html.unescape(str(text or ""))).upper()
    return " ".join(re.findall(r"[A-Z0-9]+", value))


def _atomic_write_json(path, payload):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".apple-launch-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _empty_state():
    return {
        "version": 1,
        "updatedAt": None,
        "newsroom": {"fetchedAt": 0.0, "items": []},
        "confirmedModels": {},
        "checkedCandidates": {},
    }


def load_launches_state(path=None):
    target = _launches_file(path)
    with _state_lock:
        if not os.path.exists(target):
            return _empty_state()
        try:
            with open(target, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
            if not isinstance(raw, dict):
                return _empty_state()
            state = _empty_state()
            state.update(raw)
            if not isinstance(state.get("newsroom"), dict):
                state["newsroom"] = {"fetchedAt": 0.0, "items": []}
            if not isinstance(state["newsroom"].get("items"), list):
                state["newsroom"]["items"] = []
            if not isinstance(state.get("confirmedModels"), dict):
                state["confirmedModels"] = {}
            if not isinstance(state.get("checkedCandidates"), dict):
                state["checkedCandidates"] = {}
            return state
        except (OSError, ValueError):
            return _empty_state()


def save_launches_state(state, path=None):
    target = _launches_file(path)
    with _state_lock:
        state["updatedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _atomic_write_json(target, state)
        return state


def _candidate_key(model_name):
    """Chave normalizada estável para identificar um modelo candidato."""
    m = _norm(model_name)
    m = re.sub(r"\bWI\s+FI\s+CELLULAR\b", "WI FI CELLULAR", m)
    m = re.sub(r"\bS(\d+)\b", r"SERIES \1", m)
    return m


def _detect_family(norm_model):
    for fam in _APPLE_FAMILIES:
        if norm_model == fam or norm_model.startswith(fam + " "):
            return fam
    return None


def is_confirmed_launch(model_name, path=None):
    """Retorna True se o modelo já foi oficialmente confirmado como lançamento Apple."""
    key = _candidate_key(model_name)
    if not key:
        return False
    state = load_launches_state(path)
    confirmed = state.get("confirmedModels") or {}
    if key in confirmed:
        return True
    # Compatibilidade para iPad Wi-Fi vs Wi-Fi + Cellular quando a linha base foi confirmada
    base_ipad = re.sub(r"\s+WI FI(?:\s+CELLULAR)?$", "", key).strip()
    if base_ipad != key and base_ipad in confirmed:
        return True
    # Compatibilidade para Apple Watch com tamanho/GPS quando a geração foi confirmada
    if key.startswith("APPLE WATCH "):
        watch_base = re.split(r" \d{2}\s*MM\b| GPS\b", key)[0].strip()
        if watch_base and watch_base in confirmed:
            return True
    return False


def parse_newsroom_rss(xml_bytes):
    """Extrai itens de anúncios oficiais do XML RSS do Apple Newsroom."""
    if not xml_bytes:
        return []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []
    items = []
    # Suporta RSS (<item>) e Atom (<entry>)
    entries = root.findall(".//item")
    if not entries:
        entries = [el for el in root.iter() if el.tag.endswith("entry")]
    for entry in entries[:MAX_NEWSROOM_ITEMS]:
        def _child_text(*names):
            for child in entry:
                tag = child.tag.rsplit("}", 1)[-1].lower()
                if tag in names:
                    if tag == "link" and not (child.text or "").strip():
                        href = child.attrib.get("href", "").strip()
                        if href:
                            return href
                    text = "".join(child.itertext()).strip()
                    if text:
                        return text
            return ""

        title = re.sub(r"<[^>]+>", " ", html.unescape(_child_text("title")))
        title = re.sub(r"\s+", " ", title).strip()
        desc = re.sub(r"<[^>]+>", " ", html.unescape(_child_text("description", "summary", "content")))
        desc = re.sub(r"\s+", " ", desc).strip()
        link = _child_text("link")
        pub_date = _child_text("pubdate", "updated", "published")
        if title:
            items.append({
                "title": title,
                "description": desc[:600],
                "link": link,
                "pubDate": pub_date,
            })
    return items


def fetch_apple_newsroom_rss(timeout=8):
    """Baixa e interpreta o feed RSS oficial do Apple Newsroom."""
    req = urllib.request.Request(
        NEWSROOM_RSS_URL,
        headers={"User-Agent": "OFornecedor-AppleLaunchRadar/1.0 (+https://ofornecedor.tech)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        payload = response.read(1_500_000)
    return parse_newsroom_rss(payload)


def _extract_screen_size(model_name, norm_model):
    m = re.search(r'\b(11|12\.9|13|14|15|16|24|27|8\.5)"', str(model_name or ""))
    if m:
        return m.group(1)
    if norm_model.startswith(("MACBOOK ", "IMAC ", "IPAD PRO ", "IPAD AIR ")):
        m2 = re.search(r"\b(11|13|14|15|16|24|27)\b", norm_model)
        if m2:
            return m2.group(1)
    return None


def _text_mentions_screen_size(norm_text, size):
    if not size:
        return True
    size_norm = _norm(size)
    # Aceita "14 INCH", "14 AND 16 INCH", "14 IN", "14 POL"
    patterns = [
        rf"\b{re.escape(size_norm)}\s+(?:INCH|IN)\b",
        rf"\b{re.escape(size_norm)}\s+AND\s+\d+\s+INCH\b",
        rf"\b\d+\s+AND\s+{re.escape(size_norm)}\s+INCH\b",
    ]
    return any(re.search(p, norm_text) for p in patterns)


def _text_mentions_chip(norm_text, chip):
    """Exige correspondência exata do chip (ex.: M5 não bate só com M5 PRO)."""
    if not chip:
        return True
    parts = chip.split()
    if len(parts) == 1:
        # Chip base (ex: M5, M6, A19): não pode bater somente em M5 PRO / M5 MAX / M5 ULTRA
        return bool(re.search(rf"\b{re.escape(parts[0])}\b(?!\s+(?:PRO|MAX|ULTRA)\b)", norm_text))
    return bool(re.search(rf"\b{re.escape(chip)}\b", norm_text))


def _match_single_newsroom_item(model_name, norm_model, item):
    """Verificação rigorosa se um anúncio oficial do Apple Newsroom confirma `model_name`."""
    family = _detect_family(norm_model)
    if not family:
        return False
    title = str(item.get("title") or "")
    desc = str(item.get("description") or "")
    combined_raw = f"{title} {desc}".strip()
    norm_text = _norm(combined_raw)
    if not norm_text:
        return False
    # Confirma contexto de produto/anúncio Apple
    if family not in norm_text:
        return False
    if not (_LAUNCH_CONTEXT_RE.search(combined_raw) or family in _norm(title)):
        return False

    if family == "IPHONE":
        # Exige correspondência exata do nome do iPhone (sem confundir iPhone 19 com iPhone 19 Pro)
        key = norm_model.replace("IPHONE 17 AIR", "IPHONE AIR")
        if re.search(rf"\b{re.escape(key)}\b(?!(?:\s+(?:PRO|MAX|PLUS|MINI|AIR|ULTRA|SE)\b))", norm_text):
            return True
        # "iPhone 19 Pro and iPhone 19 Pro Max" também confirma ambos
        return False

    if family == "AIRPODS":
        key = re.sub(r"\s+(?:USB C|ANC)$", "", norm_model).strip()
        # Evita AIRPODS PRO 4 bater com AIRPODS 4
        return bool(re.search(rf"\b{re.escape(key)}\b(?!\s+(?:PRO|MAX|\d)\b)", norm_text))

    if family == "APPLE WATCH":
        key = re.sub(r"\bS(\d+)\b", r"SERIES \1", norm_model)
        key = re.sub(r"\bSE(\d)\b", r"SE \1", key)
        key = re.split(r" \d{2}\s*MM\b| GPS\b", key)[0].strip()
        if key == "APPLE WATCH SE":
            return False  # ambíguo sem geração
        return bool(re.search(rf"\b{re.escape(key)}\b(?!\s+\d+\b)", norm_text))

    if family in ("MACBOOK PRO", "MACBOOK AIR", "MACBOOK NEO", "MAC MINI", "MAC STUDIO", "MAC PRO", "IMAC"):
        chip_m = re.search(r"\b(M\d+(?:\s+(?:PRO|MAX|ULTRA))?|A\d+(?:\s+PRO)?)\b", norm_model)
        if not chip_m:
            return False
        chip = chip_m.group(1)
        if not _text_mentions_chip(norm_text, chip):
            return False
        size = _extract_screen_size(model_name, norm_model)
        if size and not _text_mentions_screen_size(norm_text, size):
            return False
        if "PROLED" in norm_model and not re.search(r"\b(?:PROLED|OLED)\b", norm_text):
            return False
        return True

    if family.startswith("IPAD"):
        sub_family = family  # IPAD PRO / IPAD AIR / IPAD MINI / IPAD
        if sub_family == "IPAD" and re.search(r"\bIPAD\s+(?:PRO|AIR|MINI)\b", norm_text) and not re.search(r"\bIPAD\b(?!\s+(?:PRO|AIR|MINI)\b)", norm_text):
            return False
        chip_m = re.search(r"\b((?:M|A)\d+(?:\s+(?:PRO|MAX))?)\b", norm_model)
        gen_m = re.search(r"\b(\d+)(?:TH|ST|ND|RD|GER)?\b", norm_model[len(sub_family):])
        size = _extract_screen_size(model_name, norm_model)
        if chip_m:
            if not _text_mentions_chip(norm_text, chip_m.group(1)):
                return False
            if size and not _text_mentions_screen_size(norm_text, size):
                return False
            return True
        if gen_m:
            gen = gen_m.group(1)
            return bool(re.search(rf"\b{re.escape(sub_family)}\b.*\b(?:{gen}(?:ST|ND|RD|TH)?\s+GEN|A\d+)\b", norm_text))
        return False

    if family in ("APPLE TV", "VISION PRO", "HOMEPOD", "AIRTAG", "APPLE PENCIL"):
        return bool(re.search(rf"\b{re.escape(norm_model)}\b", norm_text))

    return False


def match_newsroom_launch(model_name, newsroom_items):
    """Procura confirmação oficial do modelo na lista de notícias do Apple Newsroom."""
    norm_model = _candidate_key(model_name)
    if not norm_model or not newsroom_items:
        return None
    for item in newsroom_items:
        if _match_single_newsroom_item(model_name, norm_model, item):
            return {
                "confirmed": True,
                "source": "apple_newsroom_rss",
                "canonicalName": str(model_name).strip(),
                "family": _detect_family(norm_model) or "",
                "officialColors": [],
                "url": item.get("link") or NEWSROOM_RSS_URL,
                "summary": item.get("title") or "",
                "reason": "confirmado_apple_newsroom",
            }
    return None


def _ai_official_name_matches_candidate(model_name, official_name):
    """Impede a IA de confirmar um modelo falso apontando outro modelo diferente."""
    cand_norm = _candidate_key(model_name)
    off_norm = _candidate_key(official_name)
    if not cand_norm or not off_norm:
        return False
    cand_family = _detect_family(cand_norm)
    if not cand_family or cand_family not in off_norm:
        return False

    # Mesmos chips (M5 vs M5 PRO vs M6 etc.)
    cand_chip = re.search(r"\b(M\d+(?:\s+(?:PRO|MAX|ULTRA))?|A\d+(?:\s+PRO)?)\b", cand_norm)
    if cand_chip and not _text_mentions_chip(off_norm, cand_chip.group(1)):
        return False

    # Mesmo tamanho de tela quando especificado
    cand_size = _extract_screen_size(model_name, cand_norm)
    if cand_size:
        size_norm = _norm(cand_size)
        if not re.search(rf"\b{re.escape(size_norm)}\b", off_norm):
            return False

    # Se for iPhone, número da geração / variante precisa coincidir
    if cand_family == "IPHONE":
        key = cand_norm.replace("IPHONE 17 AIR", "IPHONE AIR")
        if not re.search(rf"\b{re.escape(key)}\b(?!\s+(?:PRO|MAX|PLUS|MINI|AIR|ULTRA)\b)", off_norm):
            return False

    # Se for AirPods, PRO/MAX e geração precisam coincidir
    if cand_family == "AIRPODS":
        key = re.sub(r"\s+(?:USB C|ANC)$", "", cand_norm).strip()
        if not re.search(rf"\b{re.escape(key)}\b(?!\s+(?:PRO|MAX|\d)\b)", off_norm):
            return False

    # Se pedir PROLED, o nome oficial também precisa confirmar PROLED/OLED
    if "PROLED" in cand_norm and not re.search(r"\b(?:PROLED|OLED)\b", off_norm):
        return False

    return True


def verify_launch_with_ai(model_name, sample_offer=None):
    """
    Consulta opcional ao Gemini (`gemini-3.5-flash`) para verificar se um modelo pendente
    é realmente um lançamento oficial já anunciado pela Apple.
    Retorna dict estruturado ou None se a API não estiver configurada/disponível.
    """
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        return None
    try:
        from parser_listas import call_gemini_api
    except Exception:
        return None

    norm_model = _candidate_key(model_name)
    family = _detect_family(norm_model)
    if not family:
        return None

    context_line = ""
    if isinstance(sample_offer, dict):
        context_line = str(sample_offer.get("linhaOriginal") or "").strip()[:240]

    prompt = (
        f"Verifique rigorosamente se o produto Apple abaixo É UM LANÇAMENTO OFICIAL JÁ ANUNCIADO PELA APPLE: \"{model_name}\".\n"
        + (f"Contexto de lista de fornecedor: \"{context_line}\"\n" if context_line else "")
        + "REGRAS OBRIGATÓRIAS:\n"
        "1. Só retorne exists=true se a Apple JÁ anunciou/lançou oficialmente EXATAMENTE esse modelo, geração, chip e tamanho de tela.\n"
        "2. Se for rumor, vazamento, erro de digitação, tamanho de tela inexistente (ex: MacBook Pro M5 13\" ou 16\" base M5), "
        "chip inexistente ou modelo futuro não anunciado (ex: iPhone 19, AirPods Pro 4), retorne exists=false.\n"
        "3. Se exists=true, liste em official_colors APENAS as cores oficiais da caixa/hardware em inglês.\n"
        "4. Retorne APENAS JSON válido no formato:\n"
        "{\"exists\": false, \"official_name\": \"\", \"family\": \"\", \"official_colors\": [], \"confidence\": 0.0, \"summary\": \"\"}"
    )

    raw = call_gemini_api(prompt)
    if not raw:
        return None
    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None

    exists = bool(parsed.get("exists") is True)
    try:
        confidence = float(parsed.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    official_name = str(parsed.get("official_name") or "").strip()
    summary = str(parsed.get("summary") or "").strip()[:240]
    colors = [str(c).strip() for c in (parsed.get("official_colors") or []) if str(c).strip()]

    if exists and confidence >= AI_MIN_CONFIDENCE and _ai_official_name_matches_candidate(model_name, official_name):
        return {
            "confirmed": True,
            "source": "gemini_launch_verifier",
            "canonicalName": str(model_name).strip(),
            "officialName": official_name,
            "family": family,
            "officialColors": colors,
            "confidence": confidence,
            "url": "",
            "summary": summary or official_name,
            "reason": "confirmado_ia_oficial",
        }
    return {
        "confirmed": False,
        "source": "gemini_launch_verifier",
        "canonicalName": str(model_name).strip(),
        "family": family,
        "officialColors": [],
        "confidence": confidence,
        "url": "",
        "summary": summary,
        "reason": "rejeitado_ia_nao_oficial" if not exists else "rejeitado_ia_baixa_confianca_ou_divergencia",
    }


def verify_candidate_launch(model_name, sample_offer=None, newsroom_items=None, use_ai=True, state=None):
    """
    Analisa um modelo candidato em 3 camadas:
    1. Guias oficiais `support.apple.com` + lançamentos já confirmados (`apple_reference.model_status`)
    2. Feed oficial Apple Newsroom RSS (`match_newsroom_launch`)
    3. Validação estrita por IA Gemini (`verify_launch_with_ai`), se habilitada
    """
    norm_model = _candidate_key(model_name)
    family = _detect_family(norm_model)
    if not norm_model or not family:
        return {
            "confirmed": False,
            "source": "filter",
            "canonicalName": str(model_name or "").strip(),
            "family": family or "",
            "officialColors": [],
            "reason": "familia_apple_nao_identificada",
            "url": "",
            "summary": "",
        }

    # Camada 1: Guias oficiais Apple / tabela já confirmada
    if apple_reference.model_status(model_name) is True:
        return {
            "confirmed": True,
            "source": "apple_support_guides",
            "canonicalName": str(model_name).strip(),
            "family": family,
            "officialColors": [],
            "reason": "confirmado_guia_oficial_apple",
            "url": "",
            "summary": "Consta no índice oficial da Apple",
        }

    # Camada 2: Apple Newsroom RSS oficial
    rss_hit = match_newsroom_launch(model_name, newsroom_items or [])
    if rss_hit:
        return rss_hit

    # Evita reconsultar IA em loop para o mesmo modelo rejeitado nas últimas 24h
    checked_map = (state or {}).get("checkedCandidates") or {}
    cached = checked_map.get(norm_model)
    now = time.time()
    if isinstance(cached, dict) and now - float(cached.get("checkedAt") or 0) < CANDIDATE_RECHECK_TTL_SECONDS:
        return {
            "confirmed": False,
            "source": cached.get("source") or "cache",
            "canonicalName": str(model_name).strip(),
            "family": family,
            "officialColors": [],
            "reason": cached.get("reason") or "nao_confirmado_em_fontes_oficiais",
            "url": "",
            "summary": cached.get("summary") or "",
        }

    # Camada 3: Verificação estrita via Gemini IA (quando configurado)
    if use_ai:
        ai_res = verify_launch_with_ai(model_name, sample_offer=sample_offer)
        if ai_res is not None:
            return ai_res

    return {
        "confirmed": False,
        "source": "apple_guides_and_newsroom",
        "canonicalName": str(model_name).strip(),
        "family": family,
        "officialColors": [],
        "reason": "nao_confirmado_em_fontes_oficiais",
        "url": "",
        "summary": "",
        "transient": bool(use_ai),
    }
def _seed_colors_if_available(model_name, official_colors, source):
    if not official_colors:
        return []
    try:
        import color_guardian
        if hasattr(color_guardian, "register_learned_colors"):
            return color_guardian.register_learned_colors(model_name, official_colors, source=source)
    except Exception:
        pass
    return []


def run_apple_launch_audit(
    pending_offers,
    refresh_guides=True,
    force_refresh=False,
    fetch_rss=True,
    use_ai=True,
    launches_path=None,
    audit_path=None,
):
    """
    Executa uma rodada completa do Robô Radar de Lançamentos Apple:
    - Atualiza guias oficiais `support.apple.com` (com cache de 6h)
    - Atualiza feed oficial Apple Newsroom RSS (com cache de 2h)
    - Analisa cada modelo pendente em `pending_offers`
    - Confirma lançamentos reais em `lancamentos_apple.json` e devolve
      `(confirmed_offers, remaining_pending, report)` para criação automática dos novos cards.
    """
    state = load_launches_state(launches_path)
    now = time.time()
    newsroom_error = None
    guides_error = None

    if refresh_guides:
        try:
            apple_reference.refresh(force=force_refresh)
        except Exception as exc:
            guides_error = f"{type(exc).__name__}: {exc}"

    newsroom_state = state.get("newsroom") or {"fetchedAt": 0.0, "items": []}
    newsroom_items = list(newsroom_state.get("items") or [])
    newsroom_age = now - float(newsroom_state.get("fetchedAt") or 0.0)
    if fetch_rss and (force_refresh or not newsroom_items or newsroom_age >= NEWSROOM_CACHE_TTL_SECONDS):
        try:
            fetched = fetch_apple_newsroom_rss()
            if fetched:
                newsroom_items = fetched
                state["newsroom"] = {"fetchedAt": now, "items": newsroom_items}
        except Exception as exc:
            newsroom_error = f"{type(exc).__name__}: {exc}"

    pending_list = list(pending_offers or [])
    by_model = {}
    for offer in pending_list:
        model = str(offer.get("modelo") or "").strip()
        if not model:
            continue
        key = _candidate_key(model)
        if key not in by_model:
            by_model[key] = {"model": model, "sample": offer}

    confirmed_keys = set()
    newly_confirmed = []
    rejected_models = []
    state_changed = bool(state.get("newsroom", {}).get("fetchedAt") == now)

    for key, info in by_model.items():
        model = info["model"]
        verdict = verify_candidate_launch(
            model,
            sample_offer=info["sample"],
            newsroom_items=newsroom_items,
            use_ai=use_ai,
            state=state,
        )
        if verdict["confirmed"]:
            confirmed_keys.add(key)
            if key not in state["confirmedModels"] and verdict["source"] != "apple_support_guides":
                learned_colors = _seed_colors_if_available(
                    model, verdict.get("officialColors"), verdict["source"]
                )
                state["confirmedModels"][key] = {
                    "canonicalName": verdict.get("canonicalName") or model,
                    "officialName": verdict.get("officialName") or model,
                    "family": verdict.get("family") or _detect_family(key) or "",
                    "source": verdict["source"],
                    "url": verdict.get("url") or "",
                    "summary": verdict.get("summary") or "",
                    "officialColors": learned_colors or list(verdict.get("officialColors") or []),
                    "verifiedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                state["checkedCandidates"].pop(key, None)
                state_changed = True
            newly_confirmed.append({
                "model": model,
                "source": verdict["source"],
                "summary": verdict.get("summary") or "",
            })
        else:
            prev = state["checkedCandidates"].get(key)
            if verdict.get("transient"):
                pass
            elif not prev or now - float(prev.get("checkedAt") or 0) >= CANDIDATE_RECHECK_TTL_SECONDS:
                state["checkedCandidates"][key] = {
                    "model": model,
                    "confirmed": False,
                    "checkedAt": now,
                    "source": verdict["source"],
                    "reason": verdict["reason"],
                    "summary": verdict.get("summary") or "",
                }
                state_changed = True
            rejected_models.append({
                "model": model,
                "reason": verdict["reason"],
            })

    if state_changed:
        save_launches_state(state, launches_path)

    confirmed_offers = []
    remaining_pending = []
    for offer in pending_list:
        key = _candidate_key(offer.get("modelo") or "")
        if key in confirmed_keys:
            confirmed_offers.append(offer)
        else:
            remaining_pending.append(offer)

    with apple_reference.lock:
        known_official_count = sum(
            len(entry.get("names") or ()) for entry in apple_reference.index.values()
        )
    known_official_count += len(state.get("confirmedModels") or {})

    detail_parts = [
        f"{known_official_count} modelos Apple monitorados",
        f"{len(newsroom_items)} notícias oficiais",
    ]
    if by_model:
        detail_parts.append(f"{len(by_model)} pendentes analisados")
    if newly_confirmed:
        detail_parts.append(f"{len(newly_confirmed)} lançamento(s) liberado(s)")
    if rejected_models:
        detail_parts.append(f"{len(rejected_models)} não oficial(is) retido(s)")
    if not by_model:
        detail_parts.append("0 pendentes")

    report = {
        "checked": time.strftime("%d/%m/%Y %H:%M:%S"),
        "status": "OK",
        "knownOfficialCount": known_official_count,
        "confirmedRegistryCount": len(state.get("confirmedModels") or {}),
        "newsroomCount": len(newsroom_items),
        "pendingAnalyzed": len(by_model),
        "confirmedModelsCount": len(newly_confirmed),
        "confirmedOffersCount": len(confirmed_offers),
        "rejectedModelsCount": len(rejected_models),
        "confirmedModels": newly_confirmed[:15],
        "rejectedModels": rejected_models[:15],
        "guidesError": guides_error,
        "newsroomError": newsroom_error,
        "detail": " · ".join(detail_parts),
    }
    try:
        _atomic_write_json(_audit_file(audit_path), report)
    except OSError:
        pass
    return confirmed_offers, remaining_pending, report
