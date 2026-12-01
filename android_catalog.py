"""Celulares Android novos com preço e configuração na mensagem original."""
import re

BRANDS = "SAMSUNG|REDMI|REALME|POCO|XIAOMI|MOTOROLA|HONOR|INFINIX|TECNO|HOTWAV"
BRAND = re.compile(rf"\b({BRANDS})\b", re.I)
NEW = re.compile(r"\b(?:NOV[OA]S?|LACRAD[OA]S?)\b", re.I)
USED = re.compile(r"\b(?:SEMI[ -]?NOV[OA]S?|USAD[OA]S?|DESLACRAD[OA]S?|ATIVAD[OA]S?|RECONDICIONAD[OA]S?|VITRINE|CPO|AS ?IS|HSO|SWAP|MOSTRU[ÁA]RIO|GRADE [ABC]|ABERT[OA]S?|OPEN BOX|N[ÃA]O (?:NOVO|LACRADO)|SEM LACRE|CAIXA ABERTA)\b", re.I)
OTHER = re.compile(r"\b(?:PAD\s*\d*|TAB\s*\w*|TABLET|CAPA|CONTROLE|WATCH|BUDS|FONE|CARREGADOR|TELA|IPHONE|IPAD|APPLE|GARMIN|MACBOOK|AIRPODS|PS5)\b", re.I)
MEM = re.compile(r"\b(\d{1,4})\s*(?:GB)?\s*[/+]\s*(\d{1,4})\s*(?:GB?|\b)|\b(32|64|128|256|512|1024)\s*GB\b", re.I)
MODEL = re.compile(r"(?:[A-Z]{0,4}\d+[A-Z]{0,3}|(?:GALAXY |MOTO )?(?:(?:NOTE|EDGE|MAGIC|NARZO|SPARK|CAMON|HOT|SMART|ZERO|FIND|RAZR|GT|F|G|C|Z FLIP|Z FOLD) )?[A-Z]{0,3}\d+[A-Z]{0,3})(?: (?:PRO\+?|PLUS|MAX|ULTRA|LITE|POWER|PLAY|FUSION|NEO|FE|4G|5G|NFC))*")
GLOBAL_NEW = re.compile(r"^(?:TODOS(?: OS)? (?:APARELHOS |PRODUTOS )?|(?:APARELHOS|CELULARES|ANDROID[S]?) )?(?:NOVOS|LACRADOS)(?:[ ,]+(?:NOVOS|LACRADOS|VERS[ÃA]O GLOBAL))*$", re.I)


def offers(lines):
    from parser_listas import extract_price_from_line, extract_colors_list, NON_ORIGINAL
    if not any(BRAND.search(line) or re.match(r"(?:REDMI\d|GALAXY )", line, re.I) for line in lines):
        return
    global_new = next((l for l in lines if l.upper().startswith("TODOS ") and GLOBAL_NEW.fullmatch(l)), "")
    if lines and GLOBAL_NEW.fullmatch(lines[-1]) and lines[-1].upper().startswith(("APARELHOS ", "CELULARES ")):
        global_new = lines[-1]
    if any(USED.search(l) for l in lines):
        global_new = ""
    section = global_new
    scope_brand = scope_line = ""
    current = None
    for line in lines:
        u = line.upper().strip(" *.-")
        u = re.sub(rf"^M (?=(?:{BRANDS})\b)", "", u)
        if not u:
            continue
        if USED.search(u) or NON_ORIGINAL.search(u) or OTHER.search(u) or u == "FIM DE SECAO EXCLUIDA":
            section = scope_brand = scope_line = ""
            current = None
            continue
        mem = MEM.search(u)
        if not mem and GLOBAL_NEW.fullmatch(u):
            section, current = line, None
            continue
        if not mem and re.fullmatch(rf"({BRANDS}) (?:VERS[ÃA]O )?(?:(?:GLOBAL|NOVOS?|LACRADOS?) *)+(?: GARANTIA .+)?", u) and NEW.search(u):
            scope_brand, scope_line, section, current = BRAND.match(u)[1], line, line, None
            continue
        heading = re.fullmatch(rf"(?:LINHA )?({BRANDS})(?: GLOBAL)?(?: (?:NOVOS?|LACRADOS?))?", u)
        if heading:
            scope_brand, scope_line, current = heading[1], line, None
            if NEW.search(u):
                section = line
            elif section and not GLOBAL_NEW.fullmatch(section):
                section = global_new
            continue
        if mem:
            current = None
            prefix = u[:mem.start()].strip(" (.-")
            prefix = re.sub(r"^(?:CELULAR |SMARTPHONE |XIAOMI (?=REDMI|POCO))", "", prefix)
            prefix = re.sub(r"^(REDMI)(?=\d)", r"\1 ", prefix)
            bm = re.match(rf"^({BRANDS})\s+", prefix)
            brand = bm[1] if bm else ("SAMSUNG" if prefix.startswith("GALAXY ") else scope_brand)
            name = prefix[bm.end():] if bm else prefix
            name = name.replace("(", "").replace(")", "").strip()
            if not brand or not MODEL.fullmatch(name):
                continue
            if mem[3]:
                cap = mem[3] + "GB"
            else:
                ram, disk = sorted((int(mem[1]), int(mem[2])))
                if ram not in (2,3,4,6,8,12,16,18,24) or disk not in (32,64,128,256,512,1024):
                    continue
                cap = f"{ram}/{disk}GB"
            cond = line if NEW.search(u) else section or global_new
            condition_brand = BRAND.search(cond)
            if condition_brand and condition_brand[1].upper() != brand and cond != line:
                continue
            if not cond or not NEW.search(cond) or USED.search(cond):
                continue
            tail = re.sub(r"^\)\s*GB\b", "", u[mem.end():].strip()).strip(" ()-")
            network = re.findall(r"\b(?:4G|5G|NFC)\b", tail)
            model = " ".join([brand, name] + [v for v in network if v not in name.split()])
            current = (model, cap, line, cond, scope_line if not bm else "")
        elif not current:
            continue
        else:
            tail = u
        tail = re.sub(r"\s*\(?(?:NOVO|LACRADO)\)?$", "", tail).strip()
        price = extract_price_from_line(tail)
        if not price:
            if not mem:
                current = None
            continue
        model, cap, header, cond, brand_line = current
        label = re.sub(r"(?:R?\$\s*)?\d[\d.,]*\s*\$?$", "", tail).strip(" ()-")
        label = re.sub(r"\b(?:4G|5G|NFC|NOVO|LACRADO)\b", "", label).strip(" ()-")
        colors = extract_colors_list(label)
        if label and not colors:
            continue
        for color in colors or ["-"]:
            context = [header] if line == header else [header, line]
            yield dict(modelo=model, capacidade=cap, categoria="Androids", cor=color, preco=price,
                       condicao=("Novo / Lacrado" if re.search(r"\bLACRAD[OA]S?\b", cond, re.I) else "Novo — lacre não informado"), condicaoVerificada=True,
                       androidMarcaOriginal=brand_line,
                       contextoOriginal="\n".join([cond] + context), linhaOriginal=line)
