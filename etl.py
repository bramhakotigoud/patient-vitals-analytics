import pandas as pd
from models import get_connection, init_db

CSV_PATH = "data/vitals.csv"

def classify_risk(row):
    disease   = row["disease"]
    treatment = row["treatment"]
    bp        = row["bp"]
    sugar     = row["sugar"]
    temp      = row["temp"]
    spo2      = row["spo2"]

    # ---- CRITICAL RULES ----
    # Heart disease + bad vitals
    if disease == "Heart Disease" and (bp >= 160 or spo2 <= 92 or temp >= 101):
        return "CRITICAL", 3

    # Diabetes + very high sugar
    if disease == "Diabetes" and sugar >= 250:
        return "CRITICAL", 3

    # Any disease + very bad vitals
    if bp >= 180 or sugar >= 300 or spo2 <= 90:
        return "CRITICAL", 3

    # ---- HIGH RISK RULES ----
    # Hypertension with high BP
    if disease == "Hypertension" and bp >= 140:
        # If no / irregular treatment → higher risk
        if treatment in ["None", "Irregular medication"]:
            return "HIGH_RISK", 2
        else:
            return "HIGH_RISK", 2

    # Diabetes with high sugar
    if disease == "Diabetes" and sugar >= 180:
        if treatment in ["None", "Irregular medication"]:
            return "HIGH_RISK", 2
        else:
            return "HIGH_RISK", 2

    # Heart disease but vitals stable, still high risk
    if disease == "Heart Disease":
        return "HIGH_RISK", 2

    # ---- STABLE ----
    # Normal or controlled patients
    return "STABLE", 1

def run_etl():
    init_db()

    df = pd.read_csv(CSV_PATH)

    # basic cleaning
    df = df.dropna(subset=["patient_id", "date", "disease", "treatment"])

    for col in ["bp", "sugar", "pulse", "temp", "spo2"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["bp", "sugar", "pulse", "temp", "spo2"])

    # statuses
    df["bp_status"] = df["bp"].apply(lambda x: "HIGH" if x >= 140 else "NORMAL")
    df["sugar_status"] = df["sugar"].apply(lambda x: "HIGH" if x >= 180 else "NORMAL")

    risk_status_list = []
    risk_score_list = []

    for _, r in df.iterrows():
        status, score = classify_risk(r)
        risk_status_list.append(status)
        risk_score_list.append(score)

    df["risk_status"] = risk_status_list
    df["risk_score"] = risk_score_list

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("DELETE FROM vitals")

    for _, row in df.iterrows():
        cur.execute("""
            INSERT INTO vitals
            (patient_id, date, disease, treatment,
             bp, sugar, pulse, temp, spo2,
             bp_status, sugar_status, risk_status, risk_score)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            int(row["patient_id"]),
            row["date"],
            row["disease"],
            row["treatment"],
            float(row["bp"]),
            float(row["sugar"]),
            float(row["pulse"]),
            float(row["temp"]),
            float(row["spo2"]),
            row["bp_status"],
            row["sugar_status"],
            row["risk_status"],
            float(row["risk_score"])
        ))

    conn.commit()
    conn.close()
    print("ETL completed ✅")

if __name__ == "__main__":
    run_etl()
