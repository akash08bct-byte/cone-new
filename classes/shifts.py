import re
from classes.database import get_connection


TIME_PATTERN = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")


def list_shifts():
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT
                id,
                shift AS shift_name,
                shift_start_time AS start_time,
                shift_end_time AS end_time,
                1 AS status
            FROM shift_table
            ORDER BY id
        """).fetchall()

        return [dict(row) for row in rows]


def add_shift(name, start, end):

    name = str(name).strip()
    start = str(start).strip()
    end = str(end).strip()

    if not name:
        raise ValueError("Enter a shift name.")

    if not TIME_PATTERN.fullmatch(start):
        raise ValueError("Enter a valid start time (HH:MM).")

    if not TIME_PATTERN.fullmatch(end):
        raise ValueError("Enter a valid end time (HH:MM).")

    if start == end:
        raise ValueError("Start time and end time cannot be the same.")

    with get_connection() as connection:

        result = connection.execute("""
            INSERT INTO shift_table (
                shift,
                shift_start_time,
                shift_end_time
            )
            VALUES (?, ?, ?)
            ON CONFLICT(shift) DO NOTHING
        """, (name, start, end))

        if result.rowcount == 0:
            raise ValueError("A shift with this name already exists.")

        return {
            "success": True,
            "message": "Shift added successfully."
        }


def remove_shift(shift_id):

    try:
        shift_id = int(shift_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid shift ID.")

    with get_connection() as connection:

        result = connection.execute(
            "DELETE FROM shift_table WHERE id = ?",
            (shift_id,)
        )

        if result.rowcount == 0:
            raise ValueError("This shift no longer exists.")

        return {
            "success": True,
            "message": "Shift removed successfully."
        }