import re
import sqlite3
from contextlib import closing, contextmanager

from classes.database import ensure_shift_table, get_connection


@contextmanager
def _shift_db():
    with closing(get_connection()) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN IMMEDIATE")
        ensure_shift_table(connection)
        yield connection


def list_shifts():
    with _shift_db() as connection:
        rows = connection.execute("""
            SELECT id, shift AS shift_name, shift_start_time AS start_time,
                   shift_end_time AS end_time, 1 AS status
            FROM shift_table
            ORDER BY id
        """)
        return [dict(row) for row in rows]


def add_shift(name, start, end):
    name = name.strip()
    if not name:
        raise ValueError("Enter a shift name.")
    for value in (start, end):
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
            raise ValueError("Enter a valid start and end time.")
    with _shift_db() as connection:
        result = connection.execute("""
            INSERT INTO shift_table (shift, shift_start_time, shift_end_time)
            VALUES (?, ?, ?)
            ON CONFLICT(shift) DO NOTHING
        """, (name, start, end))
        if result.rowcount == 0:
            raise ValueError("A shift with this name already exists.")


def remove_shift(shift_id):
    with _shift_db() as connection:
        result = connection.execute("DELETE FROM shift_table WHERE id = ?", (shift_id,))
        if result.rowcount == 0:
            raise ValueError("This shift no longer exists.")
