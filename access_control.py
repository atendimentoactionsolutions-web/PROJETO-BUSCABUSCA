"""
Gestão de contas com banco de dados SQLite persistente e backup automático — O Fornecedor.

Armazenamento isolado do diretório de código (na VPS: /var/lib/ofornecedor-db/accounts.db):
- NUNCA é apagado ou sobrescrito em deploys, atualizações git ou reinícios.
- Cada alteração (criar, pausar, trocar senha, alterar vencimento, remover) grava em SQLite (WAL + FULL sync),
  registra no histórico `account_audit_log` e gera backup automático em `<db_dir>/backups/`.

Regras de negócio:
- Usuário Master (`cledson`): acesso total ao /admin, SEM DFU no buscador.
- Usuário exclusivo com DFU (`admin`): único login com DFU ativo no buscador, SEM acesso ao /admin.
- Demais contas vendidas: sempre SEM DFU, acesso apenas ao buscador, bloqueio automático no vencimento.
"""
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LEGACY_ACCOUNTS_FILE = os.path.join(BASE_DIR, "usuarios_acesso.json")
LEGACY_SECRET_FILE = os.path.join(BASE_DIR, "session_secret.txt")
VPS_DEFAULT_DB_DIR = "/var/lib/ofornecedor-db"
COOKIE_NAME = "bb_session"
SESSION_MAX_AGE = 30 * 24 * 3600  # 30 dias
MAX_BACKUPS = 30

MASTER_USERNAME = "cledson"
EXCLUSIVE_DFU_USERNAME = "admin"

_db_lock = threading.RLock()
_secret_cache = None


def resolve_db_dir():
    """Retorna a pasta persistente do banco de contas (isolada do código na VPS)."""
    env_dir = os.environ.get("OFORNECEDOR_DB_DIR", "").strip()
    if env_dir:
        return env_dir
    if os.path.isdir(VPS_DEFAULT_DB_DIR):
        if os.access(VPS_DEFAULT_DB_DIR, os.W_OK):
            return VPS_DEFAULT_DB_DIR
        raise RuntimeError(f"Pasta do banco de contas sem permissão de escrita: {VPS_DEFAULT_DB_DIR}")
    return os.path.join(BASE_DIR, "data_contas")


def get_db_path():
    return os.path.join(resolve_db_dir(), "accounts.db")


def get_secret_path():
    return os.path.join(resolve_db_dir(), "session_secret.txt")


def get_backups_dir():
    return os.path.join(resolve_db_dir(), "backups")


def _ensure_db_dir():
    d = resolve_db_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.makedirs(get_backups_dir(), mode=0o700, exist_ok=True)
    return d


def _get_session_secret():
    global _secret_cache
    if _secret_cache:
        return _secret_cache
    env_sec = os.environ.get("BUSCABUSCA_SESSION_SECRET", "").strip()
    if env_sec:
        _secret_cache = env_sec
        return _secret_cache
    with _db_lock:
        _ensure_db_dir()
        sec_path = get_secret_path()
        # Migra segredo legado se existir para não derrubar sessões ativas
        if not os.path.exists(sec_path) and os.path.exists(LEGACY_SECRET_FILE):
            try:
                shutil.copy2(LEGACY_SECRET_FILE, sec_path)
                os.chmod(sec_path, 0o600)
            except OSError:
                pass
        if os.path.exists(sec_path):
            try:
                val = open(sec_path, "r", encoding="utf-8").read().strip()
                if len(val) >= 32:
                    _secret_cache = val
                    return _secret_cache
            except OSError:
                pass
        val = secrets.token_hex(32)
        try:
            fd, tmp = tempfile.mkstemp(prefix=".sec-", suffix=".tmp", dir=resolve_db_dir())
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(val + "\n")
            os.chmod(tmp, 0o600)
            os.replace(tmp, sec_path)
        except OSError:
            pass
        _secret_cache = val
        return _secret_cache


def hash_password(password):
    pw = str(password or "")
    if not pw:
        raise ValueError("A senha não pode ser vazia.")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 200_000, dklen=32)
    return f"pbkdf2_sha256${salt.hex()}${dk.hex()}"


def verify_password(password, stored_hash):
    try:
        scheme, salt_hex, hash_hex = str(stored_hash or "").split("$", 2)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        if scheme == "pbkdf2_sha256":
            actual = hashlib.pbkdf2_hmac("sha256", str(password or "").encode("utf-8"), salt, 200_000, dklen=len(expected))
            return hmac.compare_digest(actual, expected)
        if scheme == "scrypt" and hasattr(hashlib, "scrypt"):
            actual = hashlib.scrypt(str(password or "").encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
            return hmac.compare_digest(actual, expected)
        return False
    except Exception:
        return False


def normalize_username(username):
    return re.sub(r"\s+", "", str(username or "").strip().lower())


def _validate_username(username):
    u = normalize_username(username)
    if not u or len(u) < 2 or len(u) > 40 or not re.fullmatch(r"[a-z0-9._-]+", u):
        raise ValueError("Usuário inválido (use 2 a 40 caracteres: letras, números, ponto, traço ou underline).")
    return u


def _validate_expiry(expires_at):
    raw = str(expires_at or "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise ValueError("Data de vencimento inválida (use o formato AAAA-MM-DD).")
    datetime.strptime(raw, "%Y-%m-%d")
    return raw


def _today_iso():
    return time.strftime("%Y-%m-%d")


def is_expired(account):
    exp = account.get("expires_at")
    if not exp:
        return False
    return _today_iso() > str(exp)


def account_status(account):
    if not account.get("active", True):
        return "pausado"
    if is_expired(account):
        return "vencido"
    return "ativo"


def _connect():
    _ensure_db_dir()
    db_path = get_db_path()
    conn = sqlite3.connect(db_path, timeout=15.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
    except sqlite3.Error:
        conn.close()
        raise
    return conn


def _row_to_dict(row):
    return {
        "username": row["username"],
        "name": row["name"],
        "role": row["role"],
        "dfu_enabled": bool(row["dfu_enabled"]),
        "active": bool(row["active"]),
        "expires_at": row["expires_at"],
        "password_hash": row["password_hash"],
        "password_version": int(row["password_version"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "last_login_at": row["last_login_at"],
    }


def _create_schema(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            username TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            dfu_enabled INTEGER NOT NULL DEFAULT 0,
            active INTEGER NOT NULL DEFAULT 1,
            expires_at TEXT,
            password_hash TEXT NOT NULL,
            password_version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            last_login_at TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS store_settings (
            username TEXT PRIMARY KEY,
            store_name TEXT NOT NULL DEFAULT '',
            slug TEXT UNIQUE,
            public_enabled INTEGER NOT NULL DEFAULT 0,
            rules_json TEXT NOT NULL DEFAULT '{}',
            fees_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL
        )
    """)
    # Migração aditiva: nunca recria nem apaga dados existentes.
    store_cols = {r[1] for r in conn.execute("PRAGMA table_info(store_settings)").fetchall()}
    if "fees_json" not in store_cols:
        conn.execute("ALTER TABLE store_settings ADD COLUMN fees_json TEXT NOT NULL DEFAULT '{}'")
    if "logo_png" not in store_cols:
        conn.execute("ALTER TABLE store_settings ADD COLUMN logo_png BLOB")
    if "logo_updated_at" not in store_cols:
        conn.execute("ALTER TABLE store_settings ADD COLUMN logo_updated_at TEXT")
    conn.execute("""CREATE TABLE IF NOT EXISTS customer_risk_signals (
        username TEXT NOT NULL, kind TEXT NOT NULL, tag TEXT NOT NULL, seen INTEGER NOT NULL,
        PRIMARY KEY(username,kind,tag))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS customer_risk_alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, kind TEXT NOT NULL,
        observed INTEGER NOT NULL, magnitude INTEGER NOT NULL, sent INTEGER)""")
    conn.execute("CREATE INDEX IF NOT EXISTS risk_alert_lookup ON customer_risk_alerts(username,kind,observed)")
    conn.execute("""CREATE TABLE IF NOT EXISTS login_failures (
        username TEXT NOT NULL, ip_tag TEXT NOT NULL, observed INTEGER NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS login_failures_lookup ON login_failures(username,ip_tag,observed)")
    conn.execute("""CREATE TABLE IF NOT EXISTS customer_activity (
        username TEXT NOT NULL, day TEXT NOT NULL, reveals INTEGER DEFAULT 0,
        blocked INTEGER DEFAULT 0, last_block TEXT, last_reason TEXT,
        minute INTEGER DEFAULT 0, minute_count INTEGER DEFAULT 0,
        PRIMARY KEY(username, day))""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS account_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            action TEXT NOT NULL,
            username TEXT NOT NULL,
            details TEXT
        )
    """)


def is_customer(username):
    return bool(username) and username not in (MASTER_USERNAME, EXCLUSIVE_DFU_USERNAME)


def customer_activity(username, event, ip="", supplier_ref=""):
    if not is_customer(username) and event != "login":
        return
    signals = []
    if ip:
        try:
            address = ipaddress.ip_address(ip).compressed
            tag = hmac.new(_get_session_secret().encode(), ("risk-ip:" + address).encode(), hashlib.sha256).hexdigest()
            signals.append(("ips", tag, 1800, 3))
            if event == "login":
                signals.append(("rapid_ip", tag, 300, 2))
        except ValueError:
            pass
    if event == "reveal" and supplier_ref:
        signals.append(("contacts", supplier_ref, 300, 15))
    with _db_lock:
        conn = _connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            now = int(time.time())
            day = time.strftime("%Y-%m-%d")
            conn.execute("DELETE FROM customer_activity WHERE day < date(?, '-29 days')", (day,))
            conn.execute("INSERT OR IGNORE INTO customer_activity(username,day) VALUES (?,?)", (username, day))
            if event == "reveal":
                conn.execute("UPDATE customer_activity SET reveals=reveals+1 WHERE username=? AND day=?", (username, day))
            elif event == "catalog_limit":
                conn.execute("""UPDATE customer_activity SET blocked=blocked+1,last_block=?,last_reason='limite_catalogo'
                                WHERE username=? AND day=?""", (time.strftime("%H:%M:%S"), username, day))
            conn.execute("DELETE FROM customer_risk_signals WHERE seen<=?", (now-1800,))
            conn.execute("DELETE FROM customer_risk_alerts WHERE observed<? AND sent IS NOT NULL", (now-30*86400,))
            for kind, tag, window, threshold in signals:
                conn.execute("INSERT OR REPLACE INTO customer_risk_signals VALUES (?,?,?,?)", (username,kind,tag,now))
                count = conn.execute("SELECT count(*) FROM customer_risk_signals WHERE username=? AND kind=? AND seen>?",
                                     (username,kind,now-window)).fetchone()[0]
                if count >= threshold:
                    conn.execute("""INSERT INTO customer_risk_alerts(username,kind,observed,magnitude)
                        SELECT ?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM customer_risk_alerts
                        WHERE username=? AND kind=? AND observed>?)""",
                                 (username,kind,now,count,username,kind,now-3600))
            conn.commit()
        finally:
            conn.close()


def list_customer_risk_alerts():
    conn = _connect()
    try:
        return [dict(row) for row in conn.execute("""SELECT username,kind,observed,magnitude FROM customer_risk_alerts
            WHERE kind IN ('ips','rapid_ip','contacts','failed_login') ORDER BY observed DESC,id DESC LIMIT 100""")]
    finally:
        conn.close()


def record_failed_login(username, ip):
    username = normalize_username(username)[:80] or "(sem usuário)"
    try:
        address = ipaddress.ip_address(ip).compressed
    except ValueError:
        return
    tag = hmac.new(_get_session_secret().encode(), ("risk-ip:" + address).encode(), hashlib.sha256).hexdigest()
    with _db_lock:
        conn = _connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            now = int(time.time())
            conn.execute("DELETE FROM login_failures WHERE observed<?", (now - 600,))
            conn.execute("INSERT INTO login_failures VALUES (?,?,?)", (username, tag, now))
            count = conn.execute("SELECT count(*) FROM login_failures WHERE username=? AND ip_tag=? AND observed>?",
                                 (username, tag, now - 600)).fetchone()[0]
            if count >= 5:
                conn.execute("""INSERT INTO customer_risk_alerts(username,kind,observed,magnitude)
                    SELECT ?, 'failed_login', ?, ? WHERE NOT EXISTS (SELECT 1 FROM customer_risk_alerts
                    WHERE username=? AND kind='failed_login' AND observed>?)""",
                             (username, now, count, username, now - 3600))
            conn.commit()
        finally:
            conn.close()


def _log_audit(conn, action, username, details=""):
    conn.execute(
        "INSERT INTO account_audit_log (timestamp, action, username, details) VALUES (?, ?, ?, ?)",
        (time.strftime("%Y-%m-%d %H:%M:%S"), action, username, details),
    )


def _snapshot_backup(conn):
    """Salva backup JSON seguro em <db_dir>/backups/ a cada alteração de conta (mantém últimos 30)."""
    try:
        rows = [_row_to_dict(r) for r in conn.execute("SELECT * FROM accounts ORDER BY username").fetchall()]
        try:
            import base64
            stores = []
            for r in conn.execute("SELECT * FROM store_settings ORDER BY username").fetchall():
                item = dict(r)
                if isinstance(item.get("logo_png"), (bytes, bytearray)):
                    item["logo_png"] = base64.b64encode(bytes(item["logo_png"])).decode("ascii")
                stores.append(item)
        except (sqlite3.Error, TypeError, ValueError):
            stores = []
        bdir = get_backups_dir()
        os.makedirs(bdir, mode=0o700, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        target = os.path.join(bdir, f"accounts_{stamp}.json")
        fd, tmp = tempfile.mkstemp(prefix=".bak-", suffix=".tmp", dir=bdir)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"backedUpAt": time.strftime("%Y-%m-%d %H:%M:%S"), "accounts": rows, "stores": stores}, f, ensure_ascii=False, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
        # Mantém apenas os últimos MAX_BACKUPS arquivos
        files = sorted(fn for fn in os.listdir(bdir) if fn.startswith("accounts_") and fn.endswith(".json"))
        for old in files[:-MAX_BACKUPS]:
            try:
                os.remove(os.path.join(bdir, old))
            except OSError:
                pass
    except OSError:
        pass


def _migrate_legacy_json_if_needed(conn):
    """Importa automaticamente contas de usuarios_acesso.json legado sem sobrescrever quem já está no SQLite."""
    if not os.path.exists(LEGACY_ACCOUNTS_FILE):
        return
    try:
        with open(LEGACY_ACCOUNTS_FILE, "r", encoding="utf-8") as f:
            legacy = json.load(f)
        if not isinstance(legacy, dict):
            return
    except Exception:
        return
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    imported = 0
    for uname, acc in legacy.items():
        if not isinstance(acc, dict) or not acc.get("password_hash"):
            continue
        u = normalize_username(uname)
        if not u:
            continue
        role = "master" if u == MASTER_USERNAME else "user"
        dfu = 1 if u == EXCLUSIVE_DFU_USERNAME else 0
        active = 1 if (u == MASTER_USERNAME or acc.get("active", True)) else 0
        exp = None if u == MASTER_USERNAME else acc.get("expires_at")
        cur = conn.execute(
            """INSERT OR IGNORE INTO accounts
               (username, name, role, dfu_enabled, active, expires_at, password_hash, password_version, created_at, updated_at, last_login_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                u,
                str(acc.get("name") or u),
                role,
                dfu,
                active,
                exp,
                acc["password_hash"],
                int(acc.get("password_version", 1)),
                acc.get("created_at") or now,
                now,
                acc.get("last_login_at"),
            ),
        )
        if cur.rowcount:
            imported += 1
    if imported:
        _log_audit(conn, "migrate_legacy", "system", f"Importadas {imported} contas do JSON legado")


def _ensure_seed_and_invariants(conn):
    """Cria cledson/admin apenas se não existirem (NUNCA sobrescreve senhas alteradas) e garante invariantes."""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    # 1. Migra legado antes do seed (para preservar senhas/contas já existentes)
    _migrate_legacy_json_if_needed(conn)

    # 2. Insere contas padrão somente se ausentes (INSERT OR IGNORE -> nunca apaga nem reseta senha!)
    if not conn.execute("SELECT 1 FROM accounts WHERE username = ?", (MASTER_USERNAME,)).fetchone():
        conn.execute(
            """INSERT INTO accounts
               (username, name, role, dfu_enabled, active, expires_at, password_hash, password_version, created_at, updated_at, last_login_at)
               VALUES (?, ?, 'master', 0, 1, NULL, ?, 1, ?, ?, NULL)""",
            (MASTER_USERNAME, "Cledson (Master)", hash_password("cledson"), now, now),
        )
    if not conn.execute("SELECT 1 FROM accounts WHERE username = ?", (EXCLUSIVE_DFU_USERNAME,)).fetchone():
        conn.execute(
            """INSERT INTO accounts
               (username, name, role, dfu_enabled, active, expires_at, password_hash, password_version, created_at, updated_at, last_login_at)
               VALUES (?, ?, 'user', 1, 1, NULL, ?, 1, ?, ?, NULL)""",
            (EXCLUSIVE_DFU_USERNAME, "Admin", hash_password("admin"), now, now),
        )

    # 3. Garante invariantes estruturais sem nunca apagar clientes nem alterar senhas
    try:
        from price_guardian import DFU_ENABLED as _dfu_global
    except ImportError:
        _dfu_global = False
    admin_dfu = 1 if _dfu_global else 0
    conn.execute(
        "UPDATE accounts SET role='master', dfu_enabled=0, active=1, expires_at=NULL WHERE username=?",
        (MASTER_USERNAME,),
    )
    conn.execute(
        "UPDATE accounts SET role='user', dfu_enabled=? WHERE username=?",
        (admin_dfu, EXCLUSIVE_DFU_USERNAME),
    )
    conn.execute(
        "UPDATE accounts SET role='user', dfu_enabled=0 WHERE username NOT IN (?, ?)",
        (MASTER_USERNAME, EXCLUSIVE_DFU_USERNAME),
    )


def init_db():
    with _db_lock:
        conn = _connect()
        try:
            _create_schema(conn)
            _ensure_seed_and_invariants(conn)
            conn.commit()
            try:
                os.chmod(get_db_path(), 0o600)
            except OSError:
                pass
        finally:
            conn.close()


def load_accounts():
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            rows = conn.execute("SELECT * FROM accounts").fetchall()
            return {r["username"]: _row_to_dict(r) for r in rows}
        finally:
            conn.close()


def sanitize_account(acc):
    return {
        "username": acc.get("username", ""),
        "name": acc.get("name") or acc.get("username", ""),
        "role": acc.get("role", "user"),
        "dfu_enabled": bool(acc.get("dfu_enabled", False)),
        "active": bool(acc.get("active", True)),
        "status": account_status(acc),
        "expires_at": acc.get("expires_at"),
        "created_at": acc.get("created_at"),
        "last_login_at": acc.get("last_login_at"),
        "is_master": acc.get("username") == MASTER_USERNAME,
    }


def db_info():
    bdir = get_backups_dir()
    backups = 0
    if os.path.isdir(bdir):
        backups = sum(1 for fn in os.listdir(bdir) if fn.startswith("accounts_") and fn.endswith(".json"))
    return {
        "engine": "sqlite3",
        "path": get_db_path(),
        "isolated": not os.path.abspath(get_db_path()).startswith(os.path.abspath(BASE_DIR) + os.sep),
        "backupsCount": backups,
    }


def list_accounts():
    accounts = load_accounts()
    order = lambda a: (0 if a["username"] == MASTER_USERNAME else (1 if a["username"] == EXCLUSIVE_DFU_USERNAME else 2), a["username"])
    return [sanitize_account(a) for a in sorted(accounts.values(), key=order)]


def create_account(username, password, name="", expires_at=None):
    u = _validate_username(username)
    if len(str(password or "")) < 3:
        raise ValueError("A senha precisa ter pelo menos 3 caracteres.")
    exp = _validate_expiry(expires_at)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            if conn.execute("SELECT 1 FROM accounts WHERE username = ?", (u,)).fetchone():
                raise ValueError(f"O login '{u}' já existe.")
            conn.execute(
                """INSERT INTO accounts
                   (username, name, role, dfu_enabled, active, expires_at, password_hash, password_version, created_at, updated_at, last_login_at)
                   VALUES (?, ?, 'user', 0, 1, ?, ?, 1, ?, ?, NULL)""",
                (u, str(name or "").strip() or u, exp, hash_password(password), now, now),
            )
            _log_audit(conn, "create", u, f"expires_at={exp or 'sem_limite'}")
            conn.commit()
            _snapshot_backup(conn)
            row = conn.execute("SELECT * FROM accounts WHERE username = ?", (u,)).fetchone()
            return sanitize_account(_row_to_dict(row))
        finally:
            conn.close()


def set_account_active(username, active):
    u = normalize_username(username)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM accounts WHERE username = ?", (u,)).fetchone()
            if not row:
                raise ValueError("Conta não encontrada.")
            if u == MASTER_USERNAME and not active:
                raise ValueError("Não é possível pausar o usuário master.")
            conn.execute("UPDATE accounts SET active = ?, updated_at = ? WHERE username = ?", (1 if active else 0, now, u))
            _log_audit(conn, "activate" if active else "pause", u)
            conn.commit()
            _snapshot_backup(conn)
            row = conn.execute("SELECT * FROM accounts WHERE username = ?", (u,)).fetchone()
            return sanitize_account(_row_to_dict(row))
        finally:
            conn.close()


def change_account_password(username, new_password):
    u = normalize_username(username)
    if len(str(new_password or "")) < 3:
        raise ValueError("A nova senha precisa ter pelo menos 3 caracteres.")
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM accounts WHERE username = ?", (u,)).fetchone()
            if not row:
                raise ValueError("Conta não encontrada.")
            new_pv = int(row["password_version"]) + 1
            conn.execute(
                "UPDATE accounts SET password_hash = ?, password_version = ?, updated_at = ? WHERE username = ?",
                (hash_password(new_password), new_pv, now, u),
            )
            _log_audit(conn, "change_password", u, f"pv={new_pv}")
            conn.commit()
            _snapshot_backup(conn)
            row = conn.execute("SELECT * FROM accounts WHERE username = ?", (u,)).fetchone()
            return sanitize_account(_row_to_dict(row))
        finally:
            conn.close()


def update_account_expiry(username, expires_at):
    u = normalize_username(username)
    exp = _validate_expiry(expires_at)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM accounts WHERE username = ?", (u,)).fetchone()
            if not row:
                raise ValueError("Conta não encontrada.")
            if u == MASTER_USERNAME:
                raise ValueError("O usuário master não tem data de vencimento.")
            conn.execute("UPDATE accounts SET expires_at = ?, updated_at = ? WHERE username = ?", (exp, now, u))
            _log_audit(conn, "update_expiry", u, f"expires_at={exp or 'sem_limite'}")
            conn.commit()
            _snapshot_backup(conn)
            row = conn.execute("SELECT * FROM accounts WHERE username = ?", (u,)).fetchone()
            return sanitize_account(_row_to_dict(row))
        finally:
            conn.close()


def delete_account(username):
    u = normalize_username(username)
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM accounts WHERE username = ?", (u,)).fetchone()
            if not row:
                raise ValueError("Conta não encontrada.")
            if u == MASTER_USERNAME:
                raise ValueError("Não é possível remover o usuário master.")
            if u == EXCLUSIVE_DFU_USERNAME:
                raise ValueError("Não é possível remover a conta exclusiva com DFU ('admin'). Você pode pausá-la ou alterar a senha.")
            conn.execute("DELETE FROM accounts WHERE username = ?", (u,))
            conn.execute("DELETE FROM store_settings WHERE username = ?", (u,))
            conn.execute("DELETE FROM customer_risk_signals WHERE username=?", (u,))
            conn.execute("DELETE FROM customer_risk_alerts WHERE username=?", (u,))
            conn.execute("DELETE FROM customer_activity WHERE username=?", (u,))
            _log_audit(conn, "delete", u)
            conn.commit()
            _snapshot_backup(conn)
            return True
        finally:
            conn.close()


def create_session_token(account):
    issued = str(int(time.time()))
    if is_customer(account["username"]):
        issued = "c" + issued
    payload = f"{account['username']}|{int(account.get('password_version', 1))}|{issued}"
    sig = hmac.new(_get_session_secret().encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}|{sig}"


def verify_session_token(token):
    """Valida assinatura HMAC + estado em tempo real da conta no SQLite (ativa, não vencida, mesma senha)."""
    raw = str(token or "").strip()
    if not raw or raw.count("|") != 3:
        return None
    username, pv_str, issued_str, sig = raw.split("|", 3)
    payload = f"{username}|{pv_str}|{issued_str}"
    expected = hmac.new(_get_session_secret().encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        if is_customer(username):
            if not issued_str.startswith("c"):
                return None
            issued_str = issued_str[1:]
        issued = int(issued_str)
        pv = int(pv_str)
    except ValueError:
        return None
    if time.time() - issued > SESSION_MAX_AGE:
        return None
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM accounts WHERE username = ?", (username,)).fetchone()
            if not row:
                return None
            acc = _row_to_dict(row)
        finally:
            conn.close()
    if int(acc.get("password_version", 1)) != pv:
        return None
    if not acc.get("active", True):
        return None
    if is_expired(acc):
        return None
    return acc


def authenticate(username, password):
    """Retorna (ok, error_message, account_or_none, token_or_none)."""
    u = normalize_username(username)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM accounts WHERE username = ?", (u,)).fetchone()
            if not row:
                return False, "Usuário ou senha incorretos.", None, None
            acc = _row_to_dict(row)
            if not verify_password(password, acc.get("password_hash")):
                return False, "Usuário ou senha incorretos.", None, None
            if not acc.get("active", True):
                return False, "Esta conta está pausada. Fale com o administrador.", None, None
            if is_expired(acc):
                return False, f"Acesso vencido em {acc.get('expires_at')}. Fale com o administrador para renovar.", None, None
            if is_customer(u):
                _log_audit(conn, "customer_login", u)
                acc["password_version"] = secrets.randbits(60) + 2
                conn.execute("UPDATE accounts SET password_version=? WHERE username=?", (acc["password_version"], u))
            conn.execute("UPDATE accounts SET last_login_at = ? WHERE username = ?", (now, u))
            conn.commit()
            acc["last_login_at"] = now
            token = create_session_token(acc)
            return True, "", acc, token
        finally:
            conn.close()


def end_customer_session(account):
    if account and is_customer(account["username"]):
        with _db_lock:
            conn = _connect()
            try:
                conn.execute("UPDATE accounts SET password_version=password_version+1 WHERE username=? AND password_version=?",
                             (account["username"], account["password_version"]))
                conn.commit()
            finally:
                conn.close()


def extract_cookie_token(cookie_header):
    for part in str(cookie_header or "").split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k.strip() == COOKIE_NAME:
            return v.strip()
    return ""


def apply_user_pricing(products, dfu_enabled, compute_dfu_fn):
    """Aplica DFU silenciosamente SOMENTE se dfu_enabled=True (único usuário `admin`); demais recebem preço puro."""
    out = []
    strip_keys = ("alertaPreco", "alertaFaixaModelo", "observacao", "revisao", "contextoOriginal")
    for p in products:
        clean = {k: v for k, v in p.items() if k not in strip_keys}
        if dfu_enabled:
            try:
                base = float(clean.get("preco") or 0)
                if base > 0:
                    clean["preco"] = round(base + compute_dfu_fn(clean), 2)
            except (TypeError, ValueError):
                pass
        out.append(clean)
    return out


# ==============================================================================
# MARGENS DO LOJISTA E VITRINE (preço de custo -> preço da loja)
# ==============================================================================
# As regras são validadas aqui com os mesmos limites de web/store-pricing.js.
STORE_CATEGORY_IDS = ("iphone", "seminovos", "mac", "ipad", "watch", "airpods", "accessories", "imac", "mac-mini", "mac-studio", "cpo")
STORE_MAX_PERCENT = 1000
STORE_MAX_FIXED = 1000000
STORE_MAX_MODEL_RULES = 500
STORE_MAX_PATTERN_RULES = 100
STORE_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")


def _store_rule(rule):
    if not isinstance(rule, dict):
        return None
    rtype = rule.get("type")
    if rtype not in ("percent", "fixed"):
        return None
    try:
        value = float(rule.get("value"))
    except (TypeError, ValueError):
        return None
    if value != value or value < 0:
        return None
    if (rtype == "percent" and value > STORE_MAX_PERCENT) or (rtype == "fixed" and value > STORE_MAX_FIXED):
        return None
    return {"type": rtype, "value": round(value, 2)}


def _store_model_key(model):
    import unicodedata
    text = unicodedata.normalize("NFD", str(model or ""))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", text.lower()).strip()


def sanitize_store_rules(rules):
    src = rules if isinstance(rules, dict) else {}
    out = {
        "default": _store_rule(src.get("default")) or {"type": "percent", "value": 0},
        "categories": {}, "models": {}, "patterns": [],
        "seminovoReference": src.get("seminovoReference") if src.get("seminovoReference") in ("min", "trimmed") else "min",
    }
    cats = src.get("categories") if isinstance(src.get("categories"), dict) else {}
    for cid in STORE_CATEGORY_IDS:
        raw_rule = cats.get(cid)
        rule = _store_rule(raw_rule)
        if rule:
            if cid == "cpo" and isinstance(raw_rule, dict) and raw_rule.get("overrideSpecific") is True:
                rule["overrideSpecific"] = True
            out["categories"][cid] = rule
    models = src.get("models") if isinstance(src.get("models"), dict) else {}
    for key, value in list(models.items())[:STORE_MAX_MODEL_RULES]:
        k = _store_model_key(key)[:120]
        rule = _store_rule(value)
        if k and rule:
            out["models"][k] = rule
    patterns = src.get("patterns") if isinstance(src.get("patterns"), list) else []
    for item in patterns[:STORE_MAX_PATTERN_RULES]:
        if not isinstance(item, dict):
            continue
        terms = _store_model_key(item.get("match")).split()[:6]
        rule = _store_rule(item)
        if terms and rule:
            out["patterns"].append({"match": " ".join(terms)[:80], **rule})
    return out


STORE_MAX_FEE_PERCENT = 30
STORE_MAX_INSTALLMENTS = 21


def _fee_rate(value):
    if value is None or value == "":
        return None
    try:
        rate = float(value)
    except (TypeError, ValueError):
        return None
    if rate != rate or rate < 0 or rate > STORE_MAX_FEE_PERCENT:
        return None
    return round(rate, 2)


def _fee_entry(value):
    if isinstance(value, dict):
        rate = _fee_rate(value.get("rate"))
        return None if rate is None else {"rate": rate, "on": value.get("on") is not False}
    rate = _fee_rate(value)
    return None if rate is None else {"rate": rate, "on": True}


def sanitize_store_fees(fees):
    """Taxas da maquininha (%): débito e crédito 1x..21x, cada uma com liga/desliga.

    Mesmo formato de web/store-pricing.js; aceita o formato antigo (número = ativo).
    Desligar mantém a taxa guardada."""
    src = fees if isinstance(fees, dict) else {}
    credit_src = src.get("credit") if isinstance(src.get("credit"), dict) else {}
    out = {"debit": _fee_entry(src.get("debit")), "credit": {}}
    for n in range(1, STORE_MAX_INSTALLMENTS + 1):
        entry = _fee_entry(credit_src.get(str(n), credit_src.get(n)))
        if entry is not None:
            out["credit"][str(n)] = entry
    return out


def active_store_fees(fees):
    """Somente as formas de pagamento ligadas (o que o link público pode ver)."""
    clean = sanitize_store_fees(fees)
    return {
        "debit": clean["debit"] if clean["debit"] and clean["debit"]["on"] else None,
        "credit": {n: e for n, e in clean["credit"].items() if e["on"]},
    }


def normalize_store_slug(value):
    import unicodedata
    text = unicodedata.normalize("NFD", str(value or ""))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:40].strip("-")


def _store_row_to_dict(row, username):
    if not row:
        return {"username": username, "storeName": "", "slug": "", "publicEnabled": False,
                "rules": sanitize_store_rules({}), "fees": sanitize_store_fees({}),
                "hasLogo": False, "logoVersion": "", "updatedAt": None}
    try:
        rules = json.loads(row["rules_json"] or "{}")
    except (TypeError, ValueError):
        rules = {}
    try:
        fees = json.loads(row["fees_json"] or "{}")
    except (TypeError, ValueError, IndexError, KeyError):
        fees = {}
    return {
        "username": row["username"],
        "storeName": row["store_name"] or "",
        "slug": row["slug"] or "",
        "publicEnabled": bool(row["public_enabled"]),
        "rules": sanitize_store_rules(rules),
        "fees": sanitize_store_fees(fees),
        "hasLogo": bool(row["logo_png"]) if "logo_png" in row.keys() else False,
        "logoVersion": (row["logo_updated_at"] if "logo_updated_at" in row.keys() else None) or "",
        "updatedAt": row["updated_at"],
    }


def get_store_settings(username):
    u = normalize_username(username)
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM store_settings WHERE username = ?", (u,)).fetchone()
            return _store_row_to_dict(row, u)
        finally:
            conn.close()


def can_use_store_features(username):
    """Somente a conta exclusiva `admin` pode usar Loja física, margens e taxas."""
    return normalize_username(username) == EXCLUSIVE_DFU_USERNAME


def save_store_settings(username, data):
    """Grava margens/vitrine do lojista. Nunca toca na tabela de contas."""
    u = normalize_username(username)
    data = data if isinstance(data, dict) else {}
    store_name_given = "storeName" in data
    store_name = re.sub(r"\s+", " ", str(data.get("storeName") or "")).strip()[:80] if store_name_given else None
    slug_given = "slug" in data
    slug_raw = str(data.get("slug") or "").strip()
    slug = normalize_store_slug(slug_raw) if slug_raw else ""
    public_given = "publicEnabled" in data
    public_enabled = bool(data.get("publicEnabled"))
    if slug and not STORE_SLUG_RE.match(slug):
        raise ValueError("O link da loja precisa ter de 3 a 40 letras, números ou hífens.")
    for field in ("rules", "fees"):
        if field in data and not isinstance(data[field], dict):
            raise ValueError("Formato inválido de margens ou taxas.")
    rules = sanitize_store_rules(data.get("rules"))
    fees_given = "fees" in data
    fees = sanitize_store_fees(data.get("fees"))
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            if not conn.execute("SELECT 1 FROM accounts WHERE username = ?", (u,)).fetchone():
                raise ValueError("Conta não encontrada.")
            existing = conn.execute(
                "SELECT store_name, slug, public_enabled FROM store_settings WHERE username = ?", (u,)
            ).fetchone()
            if not store_name_given:
                store_name = existing["store_name"] if existing else ""
            if not slug_given:
                slug = (existing["slug"] or "") if existing else ""
            if not public_given:
                public_enabled = bool(existing["public_enabled"]) if existing else False
            if public_enabled and not slug:
                raise ValueError("Defina o link da loja antes de ativar a vitrine pública.")
            if slug:
                other = conn.execute(
                    "SELECT username FROM store_settings WHERE slug = ? AND username <> ?", (slug, u)
                ).fetchone()
                if other:
                    raise ValueError("Este link já está em uso por outra loja. Escolha outro.")
            conn.execute(
                """INSERT INTO store_settings (username, store_name, slug, public_enabled, rules_json, fees_json, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(username) DO UPDATE SET store_name=excluded.store_name, slug=excluded.slug,
                   public_enabled=excluded.public_enabled,
                   rules_json=CASE WHEN ? THEN excluded.rules_json ELSE store_settings.rules_json END,
                   fees_json=CASE WHEN ? THEN excluded.fees_json ELSE store_settings.fees_json END, updated_at=excluded.updated_at""",
                (u, store_name, slug or None, 1 if public_enabled else 0, json.dumps(rules, ensure_ascii=False),
                 json.dumps(fees, ensure_ascii=False), now, "rules" in data, fees_given),
            )
            _log_audit(conn, "store_settings", u, f"slug={slug or '-'} public={int(public_enabled)} models={len(rules['models'])}")
            conn.commit()
            _snapshot_backup(conn)
            row = conn.execute("SELECT * FROM store_settings WHERE username = ?", (u,)).fetchone()
            return _store_row_to_dict(row, u)
        finally:
            conn.close()


def find_public_store(slug):
    """Vitrine pública: somente link ativo de conta ativa e não vencida."""
    s = normalize_store_slug(slug)
    if not s or not STORE_SLUG_RE.match(s):
        return None, None
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM store_settings WHERE slug = ? AND public_enabled = 1", (s,)).fetchone()
            if not row:
                return None, None
            acc_row = conn.execute("SELECT * FROM accounts WHERE username = ?", (row["username"],)).fetchone()
            if not acc_row:
                return None, None
            acc = _row_to_dict(acc_row)
            settings = _store_row_to_dict(row, row["username"])
        finally:
            conn.close()
    if not acc.get("active", True) or is_expired(acc):
        return None, None
    if not can_use_store_features(row["username"]):
        return None, None
    return settings, acc


# ------------------------------------------------------------------------------
# Logo da loja física (PNG, preferencialmente sem fundo)
# ------------------------------------------------------------------------------
STORE_LOGO_MAX_BYTES = 400 * 1024
STORE_LOGO_MAX_SIDE = 1600
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def validate_store_logo(data):
    """Aceita somente PNG real, até 400 KB e 1600 px; devolve os bytes."""
    import base64
    import struct
    raw = data
    if isinstance(data, str):
        text = data.strip()
        if text.startswith("data:"):
            header, _, text = text.partition(",")
            if header.lower() != "data:image/png;base64":
                raise ValueError("Envie o logo em PNG.")
        try:
            raw = base64.b64decode(text, validate=True)
        except (ValueError, TypeError):
            raise ValueError("Imagem inválida.")
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        raise ValueError("Imagem inválida.")
    raw = bytes(raw)
    if len(raw) > STORE_LOGO_MAX_BYTES:
        raise ValueError("O logo precisa ter no máximo 400 KB.")
    if not raw.startswith(PNG_SIGNATURE) or raw[12:16] != b"IHDR":
        raise ValueError("Envie o logo em PNG.")
    width, height = struct.unpack(">II", raw[16:24])
    if not (1 <= width <= STORE_LOGO_MAX_SIDE and 1 <= height <= STORE_LOGO_MAX_SIDE):
        raise ValueError("O logo precisa ter no máximo 1600 px de lado.")
    return raw


def save_store_logo(username, data):
    u = normalize_username(username)
    png = validate_store_logo(data)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            if not conn.execute("SELECT 1 FROM accounts WHERE username = ?", (u,)).fetchone():
                raise ValueError("Conta não encontrada.")
            conn.execute(
                """INSERT INTO store_settings (username, updated_at, logo_png, logo_updated_at) VALUES (?, ?, ?, ?)
                   ON CONFLICT(username) DO UPDATE SET logo_png=excluded.logo_png, logo_updated_at=excluded.logo_updated_at""",
                (u, now, sqlite3.Binary(png), now),
            )
            _log_audit(conn, "store_logo", u, f"bytes={len(png)}")
            conn.commit()
            _snapshot_backup(conn)
            row = conn.execute("SELECT * FROM store_settings WHERE username = ?", (u,)).fetchone()
            return _store_row_to_dict(row, u)
        finally:
            conn.close()


def delete_store_logo(username):
    u = normalize_username(username)
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            conn.execute("UPDATE store_settings SET logo_png = NULL, logo_updated_at = ? WHERE username = ?",
                         (time.strftime("%Y-%m-%d %H:%M:%S"), u))
            _log_audit(conn, "store_logo_removed", u)
            conn.commit()
            _snapshot_backup(conn)
            row = conn.execute("SELECT * FROM store_settings WHERE username = ?", (u,)).fetchone()
            return _store_row_to_dict(row, u)
        finally:
            conn.close()


def get_store_logo(username):
    u = normalize_username(username)
    with _db_lock:
        init_db()
        conn = _connect()
        try:
            row = conn.execute("SELECT logo_png FROM store_settings WHERE username = ?", (u,)).fetchone()
            return bytes(row["logo_png"]) if row and row["logo_png"] else None
        finally:
            conn.close()
