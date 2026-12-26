import os
import sqlite3
import sys
from datetime import datetime


def is_android() -> bool:
    return (
        sys.platform == "android"
        or "ANDROID_ROOT" in os.environ
        or "ANDROID_ARGUMENT" in os.environ
        or "ANDROID_DATA" in os.environ
    )


def get_db_path():
    if is_android():
        data_dir = os.environ.get("FLET_APP_STORAGE_DATA") or os.path.expanduser("~")
        os.makedirs(data_dir, exist_ok=True)
        return os.path.join(data_dir, "medications.db")
    if getattr(sys, "frozen", False):
        base_dir = os.path.dirname(sys.executable)
    else:
        main_path = os.path.abspath(sys.argv[0])
        main_dir = os.path.dirname(main_path)
        if os.path.basename(main_dir) == "src":
            base_dir = os.path.dirname(main_dir)
        else:
            base_dir = main_dir
    return os.path.join(base_dir, "medications.db")


DB_NAME = get_db_path()


def _compute_daily_equivalent(
    dose_amount: float,
    schedule_times: str,
    frequency_type: str,
    frequency_value: str,
) -> float:
    """Compute average daily consumption from dose amount, times/day, and frequency."""
    times = [t.strip() for t in (schedule_times or "").split(",") if t.strip()]
    intakes_per_day = max(1, len(times))
    per_scheduled_day = max(0.0, float(dose_amount)) * intakes_per_day

    if frequency_type == "every_n_days":
        try:
            n = max(1, int(frequency_value or 1))
        except ValueError:
            n = 1
        return per_scheduled_day / n
    if frequency_type == "weekdays":
        days = [d.strip() for d in (frequency_value or "").split(",") if d.strip()]
        if not days:
            return 0.0
        return per_scheduled_day * (len(days) / 7.0)
    return per_scheduled_day


def create_tables():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        """CREATE TABLE IF NOT EXISTS medications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            type TEXT NOT NULL,
            pieces_per_box INTEGER NOT NULL,
            current_boxes INTEGER NOT NULL DEFAULT 0,
            current_pieces REAL NOT NULL DEFAULT 0,
            inventory_date TEXT
        )"""
    )

    c.execute("PRAGMA table_info(medications)")
    med_cols = [col[1] for col in c.fetchall()]
    if "inventory_date" not in med_cols:
        c.execute("ALTER TABLE medications ADD COLUMN inventory_date TEXT")

    c.execute(
        """CREATE TABLE IF NOT EXISTS dosages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            med_id INTEGER NOT NULL,
            dosage_per_day REAL NOT NULL DEFAULT 0,
            dose_amount REAL DEFAULT 1.0,
            schedule_times TEXT DEFAULT 'Πρωί',
            frequency_type TEXT DEFAULT 'daily',
            frequency_value TEXT DEFAULT '1',
            meal_relation TEXT DEFAULT 'Οποτεδήποτε',
            FOREIGN KEY (med_id) REFERENCES medications(id)
        )"""
    )

    c.execute("PRAGMA table_info(dosages)")
    dos_cols = [col[1] for col in c.fetchall()]
    migrations = [
        ("dose_amount", "REAL"),
        ("schedule_times", "TEXT DEFAULT 'Πρωί'"),
        ("frequency_type", "TEXT DEFAULT 'daily'"),
        ("frequency_value", "TEXT DEFAULT '1'"),
        ("meal_relation", "TEXT DEFAULT 'Οποτεδήποτε'"),
    ]
    for col_name, col_def in migrations:
        if col_name not in dos_cols:
            c.execute(f"ALTER TABLE dosages ADD COLUMN {col_name} {col_def}")

    # Backfill NULL dose_amount from existing dosage_per_day so legacy rows stay accurate
    c.execute(
        """UPDATE dosages
           SET dose_amount = COALESCE(dosage_per_day, 0),
               schedule_times = COALESCE(NULLIF(schedule_times, ''), 'Πρωί'),
               frequency_type = COALESCE(NULLIF(frequency_type, ''), 'daily'),
               frequency_value = COALESCE(NULLIF(frequency_value, ''), '1'),
               meal_relation = COALESCE(NULLIF(meal_relation, ''), 'Οποτεδήποτε')
           WHERE dose_amount IS NULL"""
    )

    c.execute(
        """CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )"""
    )

    conn.commit()
    conn.close()


def get_setting(key: str, default: str = "") -> str:
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = c.fetchone()
    conn.close()
    return row[0] if row and row[0] is not None else default


def set_setting(key: str, value: str):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()
    conn.close()


def add_medication(
    name: str,
    med_type: str,
    pieces_per_box: int,
    current_boxes: int = 0,
    current_pieces: float = 0.0,
    dosage: float | None = None,
    dose_amount: float = 1.0,
    schedule_times: str = "Πρωί",
    frequency_type: str = "daily",
    frequency_value: str = "1",
    meal_relation: str = "Οποτεδήποτε",
):
    if dosage is None:
        dosage = _compute_daily_equivalent(dose_amount, schedule_times, frequency_type, frequency_value)

    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    inv_date = datetime.now().strftime("%Y-%m-%d")
    c.execute(
        """INSERT INTO medications
           (name, type, pieces_per_box, current_boxes, current_pieces, inventory_date)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (name, med_type, int(pieces_per_box), int(current_boxes), float(current_pieces), inv_date),
    )
    med_id = c.lastrowid
    c.execute(
        """INSERT INTO dosages
           (med_id, dosage_per_day, dose_amount, schedule_times, frequency_type, frequency_value, meal_relation)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            med_id,
            float(dosage),
            float(dose_amount),
            schedule_times,
            frequency_type,
            frequency_value,
            meal_relation,
        ),
    )
    conn.commit()
    conn.close()
    return med_id


def get_all_medications():
    """Return list of tuples:
    (id, name, type, ppb, boxes, pieces, dosage_per_day, inv_date,
     dose_amount, schedule_times, frequency_type, frequency_value, meal_relation)
    """
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        """
        SELECT m.id, m.name, m.type, m.pieces_per_box, m.current_boxes, m.current_pieces,
               COALESCE(d.dosage_per_day, 0), m.inventory_date,
               COALESCE(d.dose_amount, COALESCE(d.dosage_per_day, 0)),
               COALESCE(d.schedule_times, 'Πρωί'),
               COALESCE(d.frequency_type, 'daily'),
               COALESCE(d.frequency_value, '1'),
               COALESCE(d.meal_relation, 'Οποτεδήποτε')
        FROM medications m
        LEFT JOIN dosages d ON m.id = d.med_id
        ORDER BY m.name COLLATE NOCASE ASC
        """
    )
    meds = c.fetchall()
    conn.close()
    return meds


def update_medication(
    med_id: int,
    name: str,
    med_type: str,
    pieces_per_box: int,
    current_boxes: int,
    current_pieces: float,
    dosage: float | None = None,
    dose_amount: float = 1.0,
    schedule_times: str = "Πρωί",
    frequency_type: str = "daily",
    frequency_value: str = "1",
    meal_relation: str = "Οποτεδήποτε",
):
    if dosage is None:
        dosage = _compute_daily_equivalent(dose_amount, schedule_times, frequency_type, frequency_value)

    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    inv_date = datetime.now().strftime("%Y-%m-%d")
    c.execute(
        """UPDATE medications
           SET name=?, type=?, pieces_per_box=?, current_boxes=?, current_pieces=?, inventory_date=?
           WHERE id=?""",
        (name, med_type, int(pieces_per_box), int(current_boxes), float(current_pieces), inv_date, med_id),
    )

    c.execute("SELECT id FROM dosages WHERE med_id = ?", (med_id,))
    if c.fetchone():
        c.execute(
            """UPDATE dosages
               SET dosage_per_day=?, dose_amount=?, schedule_times=?,
                   frequency_type=?, frequency_value=?, meal_relation=?
               WHERE med_id=?""",
            (
                float(dosage),
                float(dose_amount),
                schedule_times,
                frequency_type,
                frequency_value,
                meal_relation,
                med_id,
            ),
        )
    else:
        c.execute(
            """INSERT INTO dosages
               (med_id, dosage_per_day, dose_amount, schedule_times, frequency_type, frequency_value, meal_relation)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                med_id,
                float(dosage),
                float(dose_amount),
                schedule_times,
                frequency_type,
                frequency_value,
                meal_relation,
            ),
        )

    conn.commit()
    conn.close()


def delete_medication(med_id: int):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("DELETE FROM medications WHERE id=?", (med_id,))
    c.execute("DELETE FROM dosages WHERE med_id=?", (med_id,))
    conn.commit()
    conn.close()


def update_stock(med_id: int, boxes: int, pieces: float):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    inv_date = datetime.now().strftime("%Y-%m-%d")
    c.execute(
        "UPDATE medications SET current_boxes = ?, current_pieces = ?, inventory_date = ? WHERE id = ?",
        (int(boxes), float(pieces), inv_date, med_id),
    )
    conn.commit()
    conn.close()


def export_data():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        """
        SELECT m.name, m.type, m.pieces_per_box, m.current_boxes, m.current_pieces,
               COALESCE(d.dosage_per_day, 0),
               COALESCE(d.dose_amount, COALESCE(d.dosage_per_day, 0)),
               COALESCE(d.schedule_times, 'Πρωί'),
               COALESCE(d.frequency_type, 'daily'),
               COALESCE(d.frequency_value, '1'),
               COALESCE(d.meal_relation, 'Οποτεδήποτε')
        FROM medications m
        LEFT JOIN dosages d ON m.id = d.med_id
        """
    )
    rows = c.fetchall()
    conn.close()

    data = []
    for row in rows:
        data.append(
            {
                "name": row[0],
                "type": row[1],
                "pieces_per_box": row[2],
                "current_boxes": row[3],
                "current_pieces": row[4],
                "dosage_per_day": row[5],
                "dose_amount": row[6],
                "schedule_times": row[7],
                "frequency_type": row[8],
                "frequency_value": row[9],
                "meal_relation": row[10],
            }
        )
    return data


def import_data(data_list, inventory_date: str):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("DELETE FROM medications")
    c.execute("DELETE FROM dosages")
    c.execute("DELETE FROM sqlite_sequence WHERE name IN ('medications', 'dosages')")

    for item in data_list:
        dose_amt = item.get("dose_amount", item.get("dosage_per_day", 0))
        sched_times = item.get("schedule_times", "Πρωί")
        freq_type = item.get("frequency_type", "daily")
        freq_val = str(item.get("frequency_value", "1"))
        meal_rel = item.get("meal_relation", "Οποτεδήποτε")
        dosage_day = item.get(
            "dosage_per_day",
            _compute_daily_equivalent(dose_amt, sched_times, freq_type, freq_val),
        )

        c.execute(
            """INSERT INTO medications
               (name, type, pieces_per_box, current_boxes, current_pieces, inventory_date)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                item["name"],
                item["type"],
                int(item["pieces_per_box"]),
                int(item["current_boxes"]),
                float(item["current_pieces"]),
                inventory_date,
            ),
        )
        med_id = c.lastrowid
        c.execute(
            """INSERT INTO dosages
               (med_id, dosage_per_day, dose_amount, schedule_times, frequency_type, frequency_value, meal_relation)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (med_id, float(dosage_day), float(dose_amt), sched_times, freq_type, freq_val, meal_rel),
        )

    conn.commit()
    conn.close()
