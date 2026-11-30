import sqlite3
from pathlib import Path
from paths import DB_PATH, SETTINGS_JSON
import json


def get_connection():
    conn = sqlite3.connect(
        str(DB_PATH),
        timeout=30,
        check_same_thread=False
    )
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def create_tables():
    with get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS shift_table (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shift TEXT UNIQUE NOT NULL,
                shift_start_time DATETIME NOT NULL,
                shift_end_time DATETIME NOT NULL,
                created_at DATETIME DEFAULT (datetime('now', 'localtime')),
                updated_at DATETIME DEFAULT (datetime('now', 'localtime'))
            )
        """)

        conn.commit()



# if __name__ == "__main__":
#     create_tables()
#     print("✅ Database tables ready")