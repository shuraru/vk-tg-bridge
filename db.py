import sqlite3
import threading

_lock = threading.Lock()
_conn = None


def init(path: str):
    global _conn
    _conn = sqlite3.connect(path, check_same_thread=False)
    _conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            tg_id INTEGER PRIMARY KEY,
            vk_token TEXT,
            active_peer INTEGER
        )
    """)
    _conn.commit()


def save_token(tg_id: int, token: str):
    with _lock:
        _conn.execute(
            "INSERT INTO users(tg_id, vk_token, active_peer) VALUES (?, ?, NULL) "
            "ON CONFLICT(tg_id) DO UPDATE SET vk_token = excluded.vk_token, active_peer = NULL",
            (tg_id, token),
        )
        _conn.commit()


def get_token(tg_id: int):
    with _lock:
        row = _conn.execute("SELECT vk_token FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
    return row[0] if row else None


def get_active(tg_id: int):
    with _lock:
        row = _conn.execute("SELECT active_peer FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
    return row[0] if row else None


def set_active(tg_id: int, peer: int):
    with _lock:
        _conn.execute("UPDATE users SET active_peer = ? WHERE tg_id = ?", (peer, tg_id))
        _conn.commit()


def delete_user(tg_id: int):
    with _lock:
        _conn.execute("DELETE FROM users WHERE tg_id = ?", (tg_id,))
        _conn.commit()


def all_tokens():
    with _lock:
        return _conn.execute("SELECT tg_id, vk_token FROM users").fetchall()
