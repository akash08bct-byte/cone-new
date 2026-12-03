import sqlite3
from contextlib import closing
import json
from pathlib import Path
from paths import DB_PATH,SETTINGS_JSON


def get_connection():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row  # Add this line
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def load_settings(settings_path=SETTINGS_JSON):
    settings_path = Path(settings_path)

    if not settings_path.exists():
        dummy_settings = {
            "camera_name": "lucid",
            "jobid": "",
            "tip_images_selected": [],
            "min_exposure": 1.0,
            "top_white_threshold": 86.0,
            "top_uv_threshold": 56.0,
            "tip_threshold": 2,
            "white_exposure": 500.0,
            "uv_exposure": 80000.0
        }


        try:
            with open(settings_path, "w", encoding="utf-8") as f:
                json.dump(dummy_settings, f, indent=2)
            print(f"✅ Dummy settings.json created: {settings_path}")
        except Exception as e:
            raise RuntimeError(f"Failed to create settings.json: {e}")

    # # ---------- Load settings ----------
    # try:
    #     with open(settings_path, "r", encoding="utf-8") as f:
    #         return json.load(f)
    # except Exception as e:
    #     raise RuntimeError(f"Failed to read settings.json: {e}")

    
def ensure_shift_table(conn = get_connection()):

    conn.execute("""
    CREATE TABLE IF NOT EXISTS cone_entry (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        shift_id INTEGER DEFAULT 0,
        shift_count INTEGER DEFAULT 0,
        batch_no INTEGER DEFAULT 0,
        jobid TEXT DEFAULT NULL,
        tip_result TEXT DEFAULT NULL,
        top_result TEXT DEFAULT NULL,
        top_uv_result TEXT DEFAULT NULL,
        bottom_result TEXT DEFAULT NULL,
        bottom_uv_result TEXT DEFAULT NULL,
        defect_img_path TEXT DEFAULT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # 3) idle_table
    conn.execute("""
    CREATE TABLE IF NOT EXISTS idle_table (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        start_time TIMESTAMP,
        end_time TIMESTAMP,
        jobid TEXT DEFAULT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    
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
    load_settings()
    ensure_shift_table()


def create_cone_entry(jobid,tip_result,image_path = None, shift_id=0, shift_count=0, batch_no=0):
    conn = get_connection()

    try:
        cur = conn.execute("""
            INSERT INTO cone_entry (
                shift_id,
                shift_count,
                batch_no,
                jobid,tip_result,defect_img_path
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (shift_id, shift_count, batch_no, jobid, tip_result, image_path))

        conn.commit()
        return cur.lastrowid

    except sqlite3.Error as e:
        conn.rollback()
        print("Create cone entry error:", e)
        return None

    finally:
        conn.close()


def update_cone_entry(entry_id, column, result, image_path=None):
    allowed_columns = {
        "top_result",
        "top_uv_result"
    }

    if column not in allowed_columns:
        raise ValueError("Invalid inspection column")

    conn = get_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        row = conn.execute("""
            SELECT id
            FROM cone_entry
            WHERE id = ?
        """, (entry_id,)).fetchone()

        if row is None:
            raise ValueError(f"Cone entry {entry_id} not found")

        query = f"""
            UPDATE cone_entry
            SET {column} = ?,
                defect_img_path = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """

        cur = conn.execute(query, (
            result,
            image_path,
            entry_id
        ))

        conn.commit()
        return cur.rowcount > 0

    except Exception as e:
        conn.rollback()
        print("Update cone entry error:", e)
        return False

    finally:
        conn.close()


# ---------------------------
# INSERT / UPDATE / DELETE
# ---------------------------
def execute(query, values=None):
    try:
        conn = get_connection()
        cur = conn.cursor()

        if values is not None:
            cur.execute(query, values)
        else:
            cur.execute(query)

        conn.commit()

        q = query.strip().lower()

        if q.startswith("insert"):
            print(cur.lastrowid)
            return cur.lastrowid          # ✅ inserted row id

        if q.startswith("update") or q.startswith("delete"):
            return cur.rowcount           # ✅ affected rows count

        return True

    except Exception as e:
        print("DB execute error:", e)
        return False
    finally:
        if conn:
            conn.close()

# ---------------------------
# FETCH ONE
# ---------------------------
def fetch_one(query, values=None):
    try:
        """
        Returns a single row.
        """
        conn = get_connection()
        cur = conn.cursor()

        if values:
            cur.execute(query, values)
        else:
            cur.execute(query)

        row = cur.fetchone()
        conn.close()
        return row
    except Exception as e:
        print(e)
        return False

# ---------------------------
# FETCH ALL
# ---------------------------
def fetch_all(query, values=None):
    try:
        """
        Returns all rows.
        """
        conn = get_connection()
        cur = conn.cursor()

        if values:
            cur.execute(query, values)
        else:
            cur.execute(query)

        rows = cur.fetchall()
        conn.close()
        return rows
    except Exception as e:
        print(e)
        return False

# ---------------------------
# FETCH MANY
# ---------------------------
def fetch_many(query, size=10, values=None):
    try:
        """
        Returns N rows.
        """
        conn = get_connection()
        cur = conn.cursor()

        if values:
            cur.execute(query, values)
        else:
            cur.execute(query)

        rows = cur.fetchmany(size)
        conn.close()
        return rows
    except Exception as e:
        print(e)
        return False
