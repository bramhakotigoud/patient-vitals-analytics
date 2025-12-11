# app.py — full file with dataset versioning and historical dashboards
from flask import (
    Flask, render_template, request, redirect, url_for, session, abort
)
from functools import wraps
import os, csv, json
from datetime import datetime, timedelta
import shutil

# pandas is used to compute metrics for historical CSVs (no DB writes)
import pandas as pd

# your existing ETL + DB helpers (must exist)
# run_etl() should read data/vitals.csv and load processed records into your DB
# get_connection(), init_db() should work as before (models.py)
from etl import run_etl
from models import get_connection, init_db

app = Flask(__name__)
app.secret_key = "super_secret_key"

# folders & files
DATA_DIR = "data"
VERSIONS_DIR = os.path.join(DATA_DIR, "versions")
UPLOAD_LOG = os.path.join(DATA_DIR, "uploads.log")
CURRENT_FILE = os.path.join(DATA_DIR, "vitals.csv")

# doctor creds (demo)
DOCTOR_USERNAME = "doctor"
DOCTOR_PASSWORD = "doc123"


# ----------------- helpers -----------------

def ensure_dirs():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(VERSIONS_DIR, exist_ok=True)

def allowed_file(filename):
    return bool(filename) and filename.lower().endswith(".csv")

def make_version_filename(original_filename: str) -> str:
    # timestamp safe filename e.g. vitals_20251211T203012.csv
    ts = datetime.utcnow().strftime("%Y%m%dT%H%M%S")
    base = os.path.splitext(original_filename)[0]
    safe_base = "".join(c for c in base if c.isalnum() or c in ("_", "-"))[:40]
    return f"{safe_base}_{ts}.csv"

def append_upload_log(uploader, filename, version_filename, department="", shift="", notes=""):
    ensure_dirs()
    entry = {
        "time": datetime.utcnow().isoformat(),
        "uploader": uploader,
        "filename": filename,
        "version": version_filename,   # saved under data/versions/
        "department": department,
        "shift": shift,
        "notes": notes
    }
    with open(UPLOAD_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

def read_upload_history_all():
    """Return list of all upload entries (oldest->newest)."""
    if not os.path.exists(UPLOAD_LOG):
        return []
    rows = []
    with open(UPLOAD_LOG, "r", encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line.strip()))
            except:
                continue
    return rows

def read_upload_history_last_week():
    """Return uploads in last 7 days (most recent first)."""
    all_rows = read_upload_history_all()
    week_ago = datetime.utcnow() - timedelta(days=7)
    filtered = []
    for r in all_rows:
        try:
            t = datetime.fromisoformat(r["time"])
            if t >= week_ago:
                filtered.append(r)
        except:
            continue
    # most recent first
    filtered.sort(key=lambda x: x["time"], reverse=True)
    return filtered

def read_latest_upload():
    """Return most recent upload entry or None."""
    rows = read_upload_history_all()
    if not rows: return None
    return rows[-1]  # appends preserve chronological order

# ----------------- auth -----------------

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("doctor_logged_in"):
            return redirect(url_for("doctor_login"))
        return f(*args, **kwargs)
    return wrapper

# ----------------- routes: doctor login/logout -----------------

@app.route("/", methods=["GET", "POST"])
def doctor_login():
    error = None
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = (request.form.get("password") or "").strip()
        if username == DOCTOR_USERNAME and password == DOCTOR_PASSWORD:
            session["doctor_logged_in"] = True
            return redirect(url_for("dashboard"))
        else:
            error = "Invalid username or password"
    return render_template("login.html", error=error)

@app.route("/logout")
def logout():
    session.pop("doctor_logged_in", None)
    return redirect(url_for("doctor_login"))

# ----------------- dashboard from DB (current) -----------------

@app.route("/dashboard")
@login_required
def dashboard():
    """
    Show the CURRENT dashboard (based on DB which ETL loaded from data/vitals.csv).
    Also fetch latest upload info and past 7 days uploads to show at bottom.
    """
    # load DB-driven dashboard
    init_db()
    conn = get_connection()
    cur = conn.cursor()

    # top metrics
    cur.execute("SELECT COUNT(*) AS cnt FROM vitals")
    total_patients = cur.fetchone()["cnt"]

    cur.execute("SELECT COUNT(*) AS cnt FROM vitals WHERE risk_status='CRITICAL'")
    critical_patients = cur.fetchone()["cnt"]
    cur.execute("SELECT COUNT(*) AS cnt FROM vitals WHERE risk_status='HIGH_RISK'")
    high_risk_patients = cur.fetchone()["cnt"]
    cur.execute("SELECT COUNT(*) AS cnt FROM vitals WHERE risk_status='STABLE'")
    stable_patients = cur.fetchone()["cnt"]

    cur.execute("SELECT AVG(bp) as avg_bp, AVG(sugar) as avg_sugar, AVG(pulse) as avg_pulse FROM vitals")
    avg = cur.fetchone()

    # rows for table
    cur.execute("""
        SELECT patient_id, date, disease, treatment, bp, sugar, pulse, temp, spo2,
               bp_status, sugar_status, risk_status, risk_score
        FROM vitals
        ORDER BY date, patient_id
    """)
    patients = cur.fetchall()

    # risk distribution
    risk_counts = {"STABLE":0, "HIGH_RISK":0, "CRITICAL":0}
    for r in patients:
        rs = r["risk_status"]
        if rs in risk_counts:
            risk_counts[rs] += 1

    # disease counts
    disease_counts = {}
    for r in patients:
        d = r["disease"]
        disease_counts[d] = disease_counts.get(d, 0) + 1

    # weekday counts
    weekday_names = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]
    weekday_counts = {k:0 for k in weekday_names}
    from datetime import datetime as _dt
    for r in patients:
        try:
            dt = _dt.strptime(r["date"], "%Y-%m-%d")
            weekday_counts[weekday_names[dt.weekday()]] += 1
        except:
            pass

    conn.close()

    # latest upload + last 7 days
    latest = read_latest_upload()
    last7 = read_upload_history_last_week()

    return render_template(
        "dashboard.html",
        # metrics
        total_patients=total_patients,
        critical_patients=critical_patients,
        high_risk_patients=high_risk_patients,
        stable_patients=stable_patients,
        avg_bp=round(avg["avg_bp"],1) if avg["avg_bp"] else 0,
        avg_sugar=round(avg["avg_sugar"],1) if avg["avg_sugar"] else 0,
        avg_pulse=round(avg["avg_pulse"],1) if avg["avg_pulse"] else 0,
        # table rows
        patients=patients,
        # charts
        risk_labels=list(risk_counts.keys()),
        risk_values=list(risk_counts.values()),
        disease_labels=list(disease_counts.keys()),
        disease_values=list(disease_counts.values()),
        day_labels=weekday_names,
        day_values=[weekday_counts[n] for n in weekday_names],
        # uploads
        latest_upload=latest,
        past_uploads=last7
    )

# ----------------- view a historical version dashboard -----------------

@app.route("/dashboard/version/<version_filename>")
@login_required
def dashboard_version(version_filename):
    """
    Render a dashboard for the given version file saved under data/versions/<version_filename>.
    We compute everything from the CSV (pandas) and render using the same dashboard.html template,
    but include a flag 'viewing_version' so the template can show it's historical/read-only.
    """
    # security: disallow path traversal
    if "/" in version_filename or "\\" in version_filename:
        abort(400)

    version_path = os.path.join(VERSIONS_DIR, version_filename)
    if not os.path.exists(version_path):
        abort(404, "Version file not found")

    # read CSV via pandas
    try:
        df = pd.read_csv(version_path, dtype=str)
    except Exception as e:
        return f"Failed to read version CSV: {e}", 500

    # ensure expected columns
    expected = ["patient_id","date","disease","treatment","bp","sugar","pulse","temp","spo2"]
    missing = [c for c in expected if c not in df.columns]
    if missing:
        return f"Version CSV missing columns: {', '.join(missing)}", 400

    # convert numeric columns where possible
    for c in ["bp","sugar","pulse","temp","spo2"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")

    # compute metrics similar to DB-driven dashboard
    total_patients = int(len(df))
    # compute simple risk_status if your ETL logic is not available here.
    # If you want identical risk_status calculation, ideally call a shared function from etl.py.
    # For now, if ETL stored risk_status in DB only, we'll compute a basic proxy:
    def compute_risk(row):
        # simple heuristic: high sugar>220 or bp>170 or temp>=101.5 -> CRITICAL
        try:
            if (row.get("bp",0) and float(row.get("bp",0)) >= 170) or (row.get("sugar",0) and float(row.get("sugar",0)) >= 240) or (row.get("temp",0) and float(row.get("temp",0)) >= 101.5):
                return "CRITICAL"
            if (row.get("bp",0) and float(row.get("bp",0)) >= 150) or (row.get("sugar",0) and float(row.get("sugar",0)) >= 200):
                return "HIGH_RISK"
            return "STABLE"
        except:
            return "STABLE"

    df["risk_status"] = df.apply(lambda r: compute_risk(r), axis=1)

    critical_patients = int((df["risk_status"] == "CRITICAL").sum())
    high_risk_patients = int((df["risk_status"] == "HIGH_RISK").sum())
    stable_patients = int((df["risk_status"] == "STABLE").sum())

    avg_bp = round(pd.to_numeric(df["bp"], errors="coerce").mean(skipna=True) or 0, 1)
    avg_sugar = round(pd.to_numeric(df["sugar"], errors="coerce").mean(skipna=True) or 0, 1)
    avg_pulse = round(pd.to_numeric(df["pulse"], errors="coerce").mean(skipna=True) or 0, 1)

    # table rows as list of dicts
    patients = df.fillna("").to_dict(orient="records")

    # risk distribution
    risk_counts = {
        "STABLE": int((df["risk_status"] == "STABLE").sum()),
        "HIGH_RISK": int((df["risk_status"] == "HIGH_RISK").sum()),
        "CRITICAL": int((df["risk_status"] == "CRITICAL").sum())
    }

    # disease counts
    disease_counts = df["disease"].value_counts().to_dict()

    # weekday counts
    weekday_names = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]
    weekday_counts = {k:0 for k in weekday_names}
    for d in df["date"].astype(str).tolist():
        try:
            dt = datetime.strptime(d, "%Y-%m-%d")
            weekday_counts[weekday_names[dt.weekday()]] += 1
        except:
            pass

    # uploads context (latest + past 7) — show same lists; doctor can see which version they're viewing
    latest = read_latest_upload()
    last7 = read_upload_history_last_week()

    return render_template(
        "dashboard.html",
        total_patients=total_patients,
        critical_patients=critical_patients,
        high_risk_patients=high_risk_patients,
        stable_patients=stable_patients,
        avg_bp=avg_bp,
        avg_sugar=avg_sugar,
        avg_pulse=avg_pulse,
        patients=patients,
        risk_labels=list(risk_counts.keys()),
        risk_values=list(risk_counts.values()),
        disease_labels=list(disease_counts.keys()),
        disease_values=list(disease_counts.values()),
        day_labels=weekday_names,
        day_values=[weekday_counts[n] for n in weekday_names],
        latest_upload=latest,
        past_uploads=last7,
        viewing_version=version_filename  # template can show banner "Viewing historical: <version>"
    )

# ----------------- nurse upload with versioning -----------------

@app.route("/nurse-upload", methods=["GET", "POST"])
def nurse_upload():
    """
    Nurse upload form now:
    - saves uploaded file as data/vitals.csv (current)
    - also saves a copy in data/versions/vitals_<ts>.csv
    - logs metadata including version filename
    - runs run_etl() to load into DB
    """
    ensure_dirs()
    message = None
    history = read_upload_history_last_week()

    if request.method == "POST":
        uploader = (request.form.get("uploader") or "").strip()
        department = (request.form.get("department") or "").strip()
        shift = (request.form.get("shift") or "").strip()
        notes = (request.form.get("notes") or "").strip()

        if not uploader:
            return render_template("nurse_upload.html", message="Uploader name required", upload_history=history)

        file = request.files.get("file")
        if not file or file.filename == "":
            return render_template("nurse_upload.html", message="Please select a CSV file", upload_history=history)

        if not allowed_file(file.filename):
            return render_template("nurse_upload.html", message="Only .csv files allowed", upload_history=history)

        original_filename = file.filename
        # Save current file (overwrite)
        try:
            file.save(CURRENT_FILE)
        except Exception as e:
            return render_template("nurse_upload.html", message=f"Failed to save file: {e}", upload_history=history)

        # validate headers early
        required = ["patient_id","date","disease","treatment","bp","sugar","pulse","temp","spo2"]
        try:
            with open(CURRENT_FILE, newline='', encoding='utf-8') as f:
                reader = csv.reader(f)
                headers = next(reader)
                headers = [h.strip() for h in headers]
        except Exception as e:
            # remove bad file
            try: os.remove(CURRENT_FILE)
            except: pass
            return render_template("nurse_upload.html", message=f"Failed to read CSV: {e}", upload_history=history)

        missing = [c for c in required if c not in headers]
        if missing:
            try: os.remove(CURRENT_FILE)
            except: pass
            return render_template("nurse_upload.html", message=f"CSV missing columns: {', '.join(missing)}", upload_history=history)

        # create version copy
        version_filename = make_version_filename(original_filename)
        version_path = os.path.join(VERSIONS_DIR, version_filename)
        try:
            shutil.copyfile(CURRENT_FILE, version_path)
        except Exception as e:
            # keep going — we can still load current file, but warn
            append_upload_log(uploader, original_filename, "", department, shift, notes)
            try:
                run_etl()
                return render_template("nurse_upload.html", message=f"Saved current but failed to save version copy: {e}", upload_history=read_upload_history_last_week())
            except Exception as ex:
                return render_template("nurse_upload.html", message=f"Saved file, version failed, ETL failed: {ex}", upload_history=read_upload_history_last_week())

        # log with version filename
        append_upload_log(uploader, original_filename, version_filename, department, shift, notes)

        # run ETL to load into DB
        try:
            run_etl()
            message = "Data uploaded, version saved, and processed successfully."
        except Exception as e:
            message = f"Upload saved (versioned) but ETL failed: {e}"

        history = read_upload_history_last_week()

    return render_template("nurse_upload.html", message=message, upload_history=history)


# ----------------- run server -----------------

if __name__ == "__main__":
    ensure_dirs()
    app.run(debug=True, host="127.0.0.1", port=5001)
