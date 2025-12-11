import sqlite3

DB_NAME = "patient_data.db"

def get_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS vitals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id INTEGER,
        date TEXT,
        disease TEXT,
        treatment TEXT,
        bp REAL,
        sugar REAL,
        pulse REAL,
        temp REAL,
        spo2 REAL,
        bp_status TEXT,
        sugar_status TEXT,
        risk_status TEXT,
        risk_score REAL
    )
    """)

    conn.commit()
    conn.close()

if __name__ == "__main__":
    init_db()
    print("Database created ✅")
