#!/usr/bin/env python3
"""Read-only daily operational audit for the O Fornecedor service."""

import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parents[1]
REPORT_FILE = BASE_DIR / "ultima_revisao_diaria.json"
ACCOUNT_DB = Path("/var/lib/ofornecedor-db/accounts.db")
ACCOUNT_BACKUPS = Path("/var/lib/ofornecedor-db/backups")
CAPTURE_DB = BASE_DIR / "revisao_listas" / "mensagens.sqlite3"
LOCAL_TZ = ZoneInfo("America/Sao_Paulo")
SERVICE_NAME = "disparador-pxt.service"
TIMER_NAME = "ofornecedor-daily-review.timer"
MAX_PENDING_AGE_SECONDS = 300
MAX_REPORT_AGE_SECONDS = 10 * 60


def _check(name, status, detail):
    return {"name": name, "status": status, "detail": detail}


def capture_queue_check(capture):
    try:
        pending = max(0, int(capture.get("pending") or 0))
        failed = max(0, int(capture.get("failed") or 0))
        age = max(0, int(capture.get("oldestPendingSeconds") or 0))
    except (TypeError, ValueError):
        return _check("Fila de captura", "ERRO", "estado da fila inválido")
    if failed:
        status = "ALERTA"
    elif pending and age >= MAX_PENDING_AGE_SECONDS:
        status = "ALERTA"
    elif pending:
        status = "OBSERVANDO"
    else:
        status = "OK"
    return _check(
        "Fila de captura",
        status,
        f"{pending} pendentes · {failed} falhas · mais antiga há {age}s",
    )


def activity_check(last_received_at, now):
    start = now.replace(hour=8, minute=0, second=0, microsecond=0)
    if now < start:
        return _check("Atividade de entrada", "OK", "fora do período de silêncio monitorado")
    try:
        received_ms = int(last_received_at or 0)
    except (TypeError, ValueError):
        return _check("Atividade de entrada", "ERRO", "horário da última mensagem inválido")

    reference = min(now, now.replace(hour=17, minute=0, second=0, microsecond=0))
    received_at = dt.datetime.fromtimestamp(received_ms / 1000, LOCAL_TZ) if received_ms else start
    latest_effective = max(start, min(received_at, reference))
    quiet_minutes = max(0, (reference - latest_effective).total_seconds() / 60)
    status = "ALERTA" if quiet_minutes > 25 else "OK"
    return _check(
        "Atividade de entrada",
        status,
        f"silêncio durante horário monitorado: {int(quiet_minutes)} min",
    )


def build_report(checks, now=None):
    now = now or dt.datetime.now(LOCAL_TZ)
    counts = {status: sum(item["status"] == status for item in checks)
              for status in ("OK", "OBSERVANDO", "ALERTA", "ERRO")}
    if counts["ERRO"]:
        status = "ERRO"
    elif counts["ALERTA"]:
        status = "ALERTA"
    elif counts["OBSERVANDO"]:
        status = "OBSERVANDO"
    else:
        status = "OK"
    summary = (
        f"{len(checks)} verificações · {counts['OK']} OK · "
        f"{counts['OBSERVANDO']} observando · "
        f"{counts['ALERTA'] + counts['ERRO']} com alerta/erro"
    )
    return {
        "version": 1,
        "checkedAt": now.isoformat(timespec="seconds"),
        "status": status,
        "summary": summary,
        "checks": checks,
        "policy": "Somente leitura; não altera preços, contas, catálogo nem sessão WhatsApp.",
    }


def _run(args, timeout=15):
    return subprocess.run(
        args,
        cwd=BASE_DIR,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _read_json(path):
    with path.open(encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError("relatório não é um objeto JSON")
    return value


def _fetch_local_json(url):
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=15) as response:
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        value = json.load(response)
    if not isinstance(value, dict):
        raise ValueError("resposta não é um objeto JSON")
    return value


def _report_age_seconds(value, now):
    checked = dt.datetime.strptime(value, "%d/%m/%Y %H:%M:%S").replace(tzinfo=LOCAL_TZ)
    return max(0, (now - checked).total_seconds())


def _guardian_report_check(path, name, now):
    try:
        report = _read_json(path)
        age = _report_age_seconds(str(report.get("checked") or ""), now)
        removed = max(0, int(report.get("removed") or 0))
        corrected = max(0, int(report.get("corrected") or 0))
        deduplicated = max(0, int(report.get("deduplicated") or 0))
        reclassified = max(0, int(report.get("reclassified") or 0))
    except FileNotFoundError:
        return _check(name, "ERRO", "relatório da vistoria não encontrado")
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        return _check(name, "ERRO", f"relatório inválido: {type(error).__name__}")

    actions = removed + corrected + deduplicated + reclassified
    if age > MAX_REPORT_AGE_SECONDS:
        status = "ALERTA"
    elif actions:
        status = "OBSERVANDO"
    else:
        status = "OK"
    return _check(
        name,
        status,
        f"atualizado há {int(age)}s · {corrected} corrigidos · {removed} removidos · "
        f"{deduplicated} duplicatas · {reclassified} reclassificados",
    )


def _capture_database_check(now):
    if not CAPTURE_DB.is_file():
        return _check("Completude da captura", "ERRO", "banco runtime não encontrado")
    day = now.date().isoformat()
    try:
        uri = f"{CAPTURE_DB.as_uri()}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=10) as db:
            db.execute("PRAGMA query_only = ON")
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            counts = dict(db.execute(
                "SELECT lower(status), COUNT(*) FROM resultados_captura WHERE dia=? GROUP BY lower(status)",
                (day,),
            ).fetchall())
    except sqlite3.Error as error:
        return _check("Completude da captura", "ERRO", f"banco indisponível: {type(error).__name__}")
    if integrity != "ok":
        return _check("Completude da captura", "ERRO", "integridade do banco de mensagens falhou")

    missing = sum(counts.get(key, 0) for key in ("missing", "ausente", "absent"))
    present = counts.get("present", 0)
    held = counts.get("held", 0)
    superseded = counts.get("superseded", 0)
    status = "ALERTA" if missing else "OK"
    detail = f"{present} presentes · {held} retidas · {superseded} substituídas · {missing} ausentes"
    return _check("Completude da captura", status, detail)


def _account_checks():
    checks = []
    try:
        uri = f"{ACCOUNT_DB.as_uri()}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=10) as db:
            db.execute("PRAGMA query_only = ON")
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        checks.append(_check(
            "Banco de contas",
            "OK" if integrity == "ok" else "ERRO",
            "integridade OK" if integrity == "ok" else "integridade falhou",
        ))
    except (sqlite3.Error, OSError) as error:
        checks.append(_check("Banco de contas", "ERRO", f"banco indisponível: {type(error).__name__}"))

    try:
        backups = [path for path in ACCOUNT_BACKUPS.iterdir() if path.is_file()]
        latest = max(backups, key=lambda path: path.stat().st_mtime) if backups else None
        age = max(0, dt.datetime.now().timestamp() - latest.stat().st_mtime) if latest else None
        if age is None:
            checks.append(_check("Backup de contas", "ERRO", "nenhum backup encontrado"))
        elif age > 26 * 60 * 60:
            checks.append(_check("Backup de contas", "ALERTA", f"backup mais recente há {int(age / 3600)}h"))
        else:
            checks.append(_check("Backup de contas", "OK", f"backup mais recente há {int(age / 3600)}h"))
    except OSError as error:
        checks.append(_check("Backup de contas", "ERRO", f"backup indisponível: {type(error).__name__}"))
    return checks


def _coverage_check(now):
    path = BASE_DIR / "ultima_auditoria_cobertura.json"
    try:
        report = _read_json(path)
        age = _report_age_seconds(str(report.get("checked") or ""), now)
        unmonitored = int(report.get("unmonitoredGroupsCount") or 0)
    except FileNotFoundError:
        return _check("Cobertura WhatsApp", "ERRO", "relatório de cobertura não encontrado")
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return _check("Cobertura WhatsApp", "ERRO", f"relatório inválido: {type(error).__name__}")

    if report.get("status") != "OK" or unmonitored or age > MAX_REPORT_AGE_SECONDS:
        status = "ALERTA"
    else:
        status = "OK"
    return _check(
        "Cobertura WhatsApp",
        status,
        f"{report.get('status', 'SEM STATUS')} · {unmonitored} fora do monitoramento · atualizado há {int(age)}s",
    )


def _systemd_check(unit, name):
    try:
        active = _run(["systemctl", "is-active", unit])
    except (OSError, subprocess.TimeoutExpired) as error:
        return _check(name, "ERRO", f"systemd indisponível: {type(error).__name__}")
    if active.returncode != 0 or active.stdout.strip() != "active":
        return _check(name, "ERRO", f"estado {active.stdout.strip() or 'indisponível'}")
    return _check(name, "OK", "ativo")


def _restart_check():
    try:
        result = _run(["systemctl", "show", SERVICE_NAME, "-p", "NRestarts", "--value"])
        restarts = int(result.stdout.strip()) if result.returncode == 0 else -1
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        return _check("Reinícios do serviço", "ERRO", f"consulta falhou: {type(error).__name__}")
    if restarts < 0:
        return _check("Reinícios do serviço", "ERRO", "contador indisponível")
    return _check(
        "Reinícios do serviço",
        "OK",
        f"{restarts} reinícios automáticos desde a inicialização do systemd",
    )


def _journal_check():
    try:
        result = _run([
            "journalctl", "-u", SERVICE_NAME, "--since", "24 hours ago",
            "--no-pager", "-o", "cat", "-n", "10000",
        ], timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        return _check("Conexão e limites WhatsApp", "ERRO", f"journal indisponível: {type(error).__name__}")
    if result.returncode != 0:
        return _check("Conexão e limites WhatsApp", "ERRO", "journalctl não confirmou os registros")
    lines = result.stdout.splitlines()
    disconnects = sum("Conexão fechada (" in line for line in lines)
    restarts = sum("Scheduled restart job" in line for line in lines)
    rate_limits = sum(
        "rate-overlimit" in line.lower() or "statuscode 429" in line.lower()
        or "Limite do WhatsApp (429)" in line
        for line in lines
    )
    if disconnects >= 3 or rate_limits >= 3 or restarts >= 2:
        status = "ALERTA"
    elif disconnects or rate_limits or restarts:
        status = "OBSERVANDO"
    else:
        status = "OK"
    return _check(
        "Conexão e limites WhatsApp",
        status,
        f"últimas 24h (amostra de até 10 mil logs): {disconnects} registros de fechamento · "
        f"{restarts} reinícios automáticos · {rate_limits} registros 429",
    )


def _isolated_test_project(target):
    target.mkdir()
    for pattern in ("*.py", "*.js", "*.cjs"):
        for source in BASE_DIR.glob(pattern):
            shutil.copy2(source, target / source.name)
    for name in ("package.json", "package-lock.json", "apple_reference_seed.json", "README.md", "AGENTS.md"):
        source = BASE_DIR / name
        if source.is_file():
            shutil.copy2(source, target / name)
    for name in ("tests", "web", "scripts"):
        source = BASE_DIR / name
        if source.is_dir():
            shutil.copytree(
                source,
                target / name,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    node_modules = BASE_DIR / "node_modules"
    if node_modules.is_dir():
        (target / "node_modules").symlink_to(node_modules, target_is_directory=True)
    return target


def _run_test_suites():
    with tempfile.TemporaryDirectory(prefix="ofornecedor-daily-audit-") as temp_dir:
        test_root = _isolated_test_project(Path(temp_dir) / "project")
        env = os.environ.copy()
        env.update({
            "TMPDIR": temp_dir,
            "OFORNECEDOR_DB_DIR": str(Path(temp_dir) / "accounts"),
            "BUSCABUSCA_ANOMALY_LOG_FILE": str(Path(temp_dir) / "anomalias_detectadas.json"),
            "BUSCABUSCA_CATEGORY_LEARNING_FILE": str(Path(temp_dir) / "aprendizado_categorias.json"),
            "BUSCABUSCA_APPLE_LAUNCHES_FILE": str(Path(temp_dir) / "lancamentos_apple.json"),
            "BUSCABUSCA_APPLE_LAUNCH_AUDIT_FILE": str(Path(temp_dir) / "ultima_auditoria_lancamentos.json"),
            "BUSCABUSCA_COLOR_CACHE_FILE": str(Path(temp_dir) / "apple_colors_cache.json"),
        })
        try:
            python = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                cwd=test_root, env=env, capture_output=True, text=True, timeout=600, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return _check("Suítes de testes", "ERRO", f"testes Python falharam: {type(error).__name__}")
        if python.returncode != 0:
            failure = re.search(r"FAILED \(([^)]+)\)", python.stdout + python.stderr)
            detail = f"testes Python falharam ({failure.group(1)})" if failure else "testes Python falharam"
            return _check("Suítes de testes", "ALERTA", detail)
        python_match = re.search(r"Ran (\d+) tests?", python.stdout + python.stderr)

        node = shutil.which("node")
        test_files = sorted((test_root / "tests").glob("*.test.cjs"))
        if not node or not test_files:
            return _check("Suítes de testes", "ERRO", "Node ou arquivos de teste indisponíveis")
        try:
            javascript = subprocess.run(
                [node, "--test", *map(str, test_files)],
                cwd=test_root, env=env, capture_output=True, text=True, timeout=600, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return _check("Suítes de testes", "ERRO", f"testes Node falharam: {type(error).__name__}")
        if javascript.returncode != 0:
            failed = re.search(r"^# fail (\d+)$", javascript.stdout, re.MULTILINE)
            detail = f"testes Node falharam ({failed.group(1)} falhas)" if failed else "testes Node falharam"
            return _check("Suítes de testes", "ALERTA", detail)
        js_match = re.search(r"^# tests (\d+)$", javascript.stdout, re.MULTILINE)
        python_count = python_match.group(1) if python_match else "OK"
        js_count = js_match.group(1) if js_match else "OK"
        return _check("Suítes de testes", "OK", f"{python_count} Python · {js_count} Node")


def run_audit(now=None):
    now = now or dt.datetime.now(LOCAL_TZ)
    checks = [
        _systemd_check(SERVICE_NAME, "Serviço principal"),
        _systemd_check(TIMER_NAME, "Agendamento diário"),
        _restart_check(),
    ]

    try:
        ping = _fetch_local_json("http://127.0.0.1:3050/api/ping")
        checks.append(_check(
            "API leve",
            "OK" if ping.get("ok") is True else "ALERTA",
            "respondeu" if ping.get("ok") is True else "resposta sem confirmação",
        ))
    except (OSError, ValueError, TimeoutError, json.JSONDecodeError) as error:
        checks.append(_check("API leve", "ERRO", f"sem resposta: {type(error).__name__}"))

    bridge = None
    try:
        bridge = _fetch_local_json("http://127.0.0.1:3051/api/status?lite=1")
        wa_status = bridge.get("status")
        checks.append(_check(
            "Sessão WhatsApp",
            "OK" if wa_status == "CONNECTED" else "ALERTA",
            f"estado {wa_status or 'desconhecido'} · {int(bridge.get('reconnectAttempt') or 0)} tentativas",
        ))
        checks.append(capture_queue_check(bridge.get("capture") or {}))
        checks.append(activity_check(bridge.get("lastReceivedAt"), now))
    except (OSError, ValueError, TimeoutError, json.JSONDecodeError) as error:
        checks.extend([
            _check("Sessão WhatsApp", "ERRO", f"bridge indisponível: {type(error).__name__}"),
            _check("Fila de captura", "ERRO", "estado da fila indisponível"),
            _check("Atividade de entrada", "ERRO", "estado da entrada indisponível"),
        ])

    checks.extend([
        _coverage_check(now),
        _capture_database_check(now),
        *_account_checks(),
        _guardian_report_check(BASE_DIR / "ultima_auditoria_cores.json", "Vistoria de cores", now),
        _guardian_report_check(BASE_DIR / "ultima_vistoria_5min.json", "Vistoria de catálogo", now),
        _journal_check(),
        _run_test_suites(),
    ])
    return build_report(checks, now)


def write_report(report):
    descriptor, temporary = tempfile.mkstemp(
        prefix=".daily-review-", suffix=".tmp", dir=BASE_DIR
    )
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, REPORT_FILE)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    report = run_audit()
    write_report(report)
    print(json.dumps({
        "event": "daily-review",
        "status": report["status"],
        "checkedAt": report["checkedAt"],
        "summary": report["summary"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
