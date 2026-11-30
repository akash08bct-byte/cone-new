import sqlite3
from contextlib import closing

from paths import DB_PATH


def get_connection():
    conn = sqlite3.connect(str(DB_PATH), timeout=30, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def ensure_shift_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shift_table (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shift TEXT UNIQUE NOT NULL,
            shift_start_time DATETIME NOT NULL,
            shift_end_time DATETIME NOT NULL,
            created_at DATETIME DEFAULT (datetime('now', 'localtime')),
            updated_at DATETIME DEFAULT (datetime('now', 'localtime'))
        )
    """)
    legacy = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'shifts'"
    ).fetchone()
    if not legacy:
        return

    conn.execute("CREATE TABLE IF NOT EXISTS shift_migrations (name TEXT PRIMARY KEY)")
    migration = conn.execute(
        "INSERT INTO shift_migrations (name) VALUES (?) ON CONFLICT(name) DO NOTHING",
        ("copy_legacy_shifts",),
    )
    if migration.rowcount:
        conn.execute("""
            INSERT INTO shift_table (shift, shift_start_time, shift_end_time)
            SELECT shift_name, start_time, end_time FROM shifts
            ORDER BY id
            ON CONFLICT(shift) DO NOTHING
        """)


def create_tables():
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        ensure_shift_table(conn)
