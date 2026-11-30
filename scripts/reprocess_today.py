"""Reprocessa originais vigentes pelo painel, sem editar preços nem escrever catálogo."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sys
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import painel
import daily_review
from price_guardian import validate_product


def run(apply=False):
    day = time.strftime('%Y-%m-%d')
    counts = Counter()
    with closing(daily_review.database(painel.BASE_DIR)) as db:
        current = daily_review.latest_message_keys(db, day)
        messages = db.execute('SELECT chave,dados FROM mensagens WHERE dia=? ORDER BY rowid', (day,)).fetchall()
    for key, raw in messages:
        msg = json.loads(raw)
        origin = daily_review.message_origin(msg)
        if origin and current.get(origin) != key:
            counts['superseded'] += 1
            continue
        counts['reviewed_sources'] += 1
        if not apply:
            continue
        if day != time.strftime('%Y-%m-%d'):
            raise RuntimeError('Dia mudou durante a revisão')
        req = urllib.request.Request('http://127.0.0.1:3050/api/internal/ingest-message',
            data=json.dumps(msg).encode(), headers={'Content-Type': 'application/json'}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                result = json.load(response)
            if not result.get('ok'):
                raise RuntimeError('Ingestão recusada')
            counts['processed_sources'] += 1
            counts['upserts'] += result.get('parsedCount', 0)
        except Exception as exc:
            counts['errors'] += 1
            print(json.dumps({'source': key, 'error': str(exc)}), flush=True)
        if counts['processed_sources'] % 20 == 0:
            print(json.dumps(dict(counts)), flush=True)
        time.sleep(0.1)
    # Resultado legado inválido não é oferta confirmada perdida. Preserva a
    # evidência e registra retenção; nunca força inclusão nem limpa quarentena.
    if apply:
        active = {json.dumps(painel.offer_key(row), ensure_ascii=False) for row in painel.load_produtos()}
        held = []
        for outcome in daily_review.load_capture_outcomes(painel.BASE_DIR, day):
            if outcome['status'] not in ('present', 'missing') or outcome['offerKey'] in active:
                continue
            valid, reason, _ = validate_product(dict(outcome['item']), allow_seminovo=True, log_anomalies=False)
            if not valid:
                held.append(dict(item=outcome['item'], offerKey=outcome['offerKey'], status='held', reason=reason))
        daily_review.record_capture_outcomes(painel.BASE_DIR, held)
        counts['invalid_legacy_held'] = len(held)
    print(json.dumps(dict(counts)), flush=True)
    return counts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    result = run(args.apply)
    sys.exit(1 if result['errors'] else 0)
