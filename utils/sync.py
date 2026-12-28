"""Encrypted, per-user snapshots for user-selected remote storage."""

import base64
import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from models.base import BaseModel
from models.wishlist import Wishlist
from utils import config

TABLES = ("income", "transactions", "wishlist", "budgetpolicy")
_busy = threading.local()


def _connection():
    return BaseModel.get_connection()


def _setup():
    _connection().execute("""CREATE TABLE IF NOT EXISTS sync_config (
        user_id INTEGER PRIMARY KEY, provider TEXT NOT NULL, settings BLOB NOT NULL,
        salt BLOB NOT NULL, baseline TEXT, pending INTEGER NOT NULL DEFAULT 1,
        last_sync TEXT, last_error TEXT)""")
    _connection().commit()


def _key(passphrase, salt):
    if not passphrase:
        raise ValueError("A sync passphrase is required")
    return base64.urlsafe_b64encode(Scrypt(salt=salt, length=32, n=2**14, r=8, p=1).derive(passphrase.encode()))


def _seal(value, passphrase, salt):
    encrypted = Fernet(_key(passphrase, salt)).encrypt(json.dumps(value, sort_keys=True).encode())
    return json.dumps({"salt": base64.b64encode(salt).decode(), "payload": encrypted.decode()}).encode()


def _open(value, passphrase, salt):
    try:
        envelope = json.loads(value)
        actual_salt = base64.b64decode(envelope["salt"])
        return json.loads(Fernet(_key(passphrase, actual_salt)).decrypt(envelope["payload"]))
    except (InvalidToken, ValueError) as exc:
        raise ValueError("Wrong sync passphrase or damaged snapshot") from exc


def config_for(user_id):
    _setup()
    return _connection().execute("SELECT * FROM sync_config WHERE user_id=?", (user_id,)).fetchone()


def configure(user_id, provider, settings, passphrase):
    if provider not in ("github", "smb", "postgres"):
        raise ValueError("Unsupported destination")
    salt = os.urandom(16)
    encrypted = _seal(settings, passphrase, salt)
    _setup()
    with _connection():
        _connection().execute("""INSERT INTO sync_config
            (user_id, provider, settings, salt, baseline, pending)
            VALUES (?, ?, ?, ?, NULL, 1)
            ON CONFLICT(user_id) DO UPDATE SET provider=excluded.provider,
            settings=excluded.settings, salt=excluded.salt, baseline=NULL,
            pending=1, last_error=NULL""", (user_id, provider, encrypted, salt))


def _rows(user_id):
    conn = _connection()
    result = {}
    for table in TABLES:
        result[table] = [dict(row) for row in conn.execute(
            f"SELECT * FROM {table} WHERE user_id=? ORDER BY id", (user_id,))]
    # Category names make snapshots portable across installations.
    result["categories"] = [dict(row) for row in conn.execute(
        "SELECT id, name FROM category ORDER BY id")]
    result["subcategories"] = [dict(row) for row in conn.execute(
        "SELECT id, category_id, name FROM subcategory ORDER BY id")]
    return result


def _digest(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def _location(provider, settings):
    if provider == "github":
        import requests
        repo = settings["repository"]
        response = requests.get(f"https://api.github.com/repos/{repo}",
            headers={"Authorization": f"Bearer {settings['token']}", "Accept": "application/vnd.github+json"}, timeout=20)
        response.raise_for_status()
        if not response.json().get("private"):
            raise ValueError("GitHub repository must be private")
        return repo
    if provider == "smb":
        if not settings["path"].startswith("\\\\"):
            raise ValueError("SMB path must be a UNC path")
        return settings["path"]
    return settings["dsn"]


def _read(provider, settings, user_id):
    loc = _location(provider, settings)
    if provider == "github":
        import requests
        url = f"https://api.github.com/repos/{loc}/contents/syfinance/{user_id}.json"
        r = requests.get(url, headers={"Authorization": f"Bearer {settings['token']}", "Accept": "application/vnd.github+json"}, timeout=30)
        if r.status_code == 404:
            return None, None
        r.raise_for_status()
        return base64.b64decode(r.json()["content"]), r.json()["sha"]
    if provider == "smb":
        import smbclient
        path = loc.rstrip("\\") + f"\\{user_id}.json"
        smbclient.register_session(settings["server"], username=settings["username"], password=settings["password"])
        try:
            with smbclient.open_file(path, "rb") as f:
                return f.read(), None
        except FileNotFoundError:
            return None, None
    import psycopg
    with psycopg.connect(loc) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS syfinance_snapshots (user_key TEXT PRIMARY KEY, payload BYTEA NOT NULL)")
        row = conn.execute("SELECT payload FROM syfinance_snapshots WHERE user_key=%s", (settings["user_key"],)).fetchone()
        return (bytes(row[0]), None) if row else (None, None)


def _write(provider, settings, user_id, payload, etag):
    loc = _location(provider, settings)
    if provider == "github":
        import requests
        body = {"message": "Sync syFinance snapshot", "content": base64.b64encode(payload).decode()}
        if etag:
            body["sha"] = etag
        r = requests.put(f"https://api.github.com/repos/{loc}/contents/syfinance/{user_id}.json",
            headers={"Authorization": f"Bearer {settings['token']}", "Accept": "application/vnd.github+json"}, json=body, timeout=30)
        r.raise_for_status()
    elif provider == "smb":
        import smbclient
        smbclient.register_session(settings["server"], username=settings["username"], password=settings["password"])
        smbclient.makedirs(loc, exist_ok=True)
        target = loc.rstrip("\\") + f"\\{user_id}.json"
        temporary = target + ".tmp"
        with smbclient.open_file(temporary, "wb") as f:
            f.write(payload)
        smbclient.replace(temporary, target)
    else:
        import psycopg
        with psycopg.connect(loc) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS syfinance_snapshots (user_key TEXT PRIMARY KEY, payload BYTEA NOT NULL)")
            conn.execute("INSERT INTO syfinance_snapshots (user_key, payload) VALUES (%s, %s) ON CONFLICT (user_key) DO UPDATE SET payload=excluded.payload",
                (settings["user_key"], payload))


def sync(user_id, passphrase, choice=None):
    """Return synced, conflict, or remote_found; never overwrite implicitly."""
    row = config_for(user_id)
    if row is None:
        raise ValueError("No sync destination configured")
    settings = _open(row["settings"], passphrase, row["salt"])
    local = _rows(user_id)
    local_hash = _digest(local)
    raw, etag = _read(row["provider"], settings, user_id)
    remote = _open(raw, passphrase, row["salt"]) if raw else None
    remote_hash = _digest(remote["data"]) if remote else None
    baseline = row["baseline"]
    if choice is None and remote and baseline is None:
        return "remote_found"
    if choice is None and remote_hash != baseline and local_hash != baseline:
        return "conflict"
    if choice is None and remote is not None and local_hash == remote_hash == baseline:
        final_hash = local_hash
    elif choice == "restore" or (choice is None and remote_hash != baseline):
        if remote is None:
            raise ValueError("No remote snapshot to restore")
        if remote.get("version") != 1:
            raise ValueError("Unsupported snapshot version")
        restore(user_id, remote["data"])
        final_hash = _digest(_rows(user_id))
        _write(row["provider"], settings, user_id,
            _seal({"version": 1, "data": _rows(user_id)}, passphrase, row["salt"]), etag)
    else:
        payload = _seal({"version": 1, "data": local}, passphrase, row["salt"])
        _write(row["provider"], settings, user_id, payload, etag)
        final_hash = local_hash
    with _connection():
        _connection().execute("UPDATE sync_config SET baseline=?, pending=0, last_sync=?, last_error=NULL WHERE user_id=?",
            (final_hash, datetime.now(timezone.utc).isoformat(), user_id))
    return "synced"


def restore(user_id, data):
    """Replace only one user's financial rows in one transaction."""
    if set(TABLES) - set(data):
        raise ValueError("Incomplete snapshot")
    conn = _connection()
    _busy.active = True
    try:
        with conn:
            category_map = {}
            for category in data.get("categories", []):
                existing = conn.execute("SELECT id FROM category WHERE name=?", (category["name"],)).fetchone()
                if existing is None:
                    existing = conn.execute("INSERT INTO category(name) VALUES (?) RETURNING id", (category["name"],)).fetchone()
                category_map[category["id"]] = existing[0]
            subcategory_map = {}
            for sub in data.get("subcategories", []):
                category_id = category_map[sub["category_id"]]
                existing = conn.execute("SELECT id FROM subcategory WHERE category_id=? AND name=?", (category_id, sub["name"])).fetchone()
                if existing is None:
                    existing = conn.execute("INSERT INTO subcategory(category_id,name) VALUES (?,?) RETURNING id", (category_id, sub["name"])).fetchone()
                subcategory_map[sub["id"]] = existing[0]
            for table in TABLES:
                conn.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))
                columns = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
                for source in data[table]:
                    item = dict(source)
                    item["user_id"] = user_id
                    if table == "wishlist":
                        item["priority"] = Wishlist.Priority.parse(
                            item.get("priority", Wishlist.Priority.MEDIUM)
                        )
                    if "category_id" in item:
                        item["category_id"] = category_map[item["category_id"]]
                    if "subcategory_id" in item and item["subcategory_id"] is not None:
                        item["subcategory_id"] = subcategory_map[item["subcategory_id"]]
                    item.pop("id", None)
                    item = {k: v for k, v in item.items() if k in columns}
                    conn.execute(f"INSERT INTO {table} ({','.join(item)}) VALUES ({','.join('?' for _ in item)})", tuple(item.values()))
    finally:
        _busy.active = False


def changed(user_id):
    if getattr(_busy, "active", False):
        return
    row = config_for(user_id)
    if row:
        with _connection():
            _connection().execute("UPDATE sync_config SET pending=1 WHERE user_id=?", (user_id,))


def auto_sync(user_id, passphrase):
    """Try to upload after a write; leave a pending flag on failure."""
    if not passphrase:
        return
    try:
        sync(user_id, passphrase)
    except Exception as exc:
        with _connection():
            _connection().execute("UPDATE sync_config SET last_error=? WHERE user_id=?", (str(exc), user_id))


def touch(user_id):
    """Queue a sync for a direct SQL change and try it if unlocked."""
    changed(user_id)
    try:
        import streamlit as st
        if st.session_state.get("user_id") == user_id:
            auto_sync(user_id, st.session_state.get("sync_passphrase"))
    except (RuntimeError, AttributeError):
        pass
