"""
RapidResponse EMS — Ambulance Dispatch & Emergency Response System.

Flask + SQLite + Jinja + plain CSS. Replaces Skill Swap on port 5001.
Modules: emergency incidents + dispatch workflow with timestamps,
fleet & availability, hospitals & receiving capacity, paramedics/drivers/
crews, response-time analytics (server-rendered SVG from live DB data),
reports (PDF + CSV), notifications, activity feed, audit log, global
search, sorting + pagination everywhere, secure file uploads.

Security: per-session CSRF token on every POST, werkzeug password
hashing, role decorators enforced in the backend (never just hidden
buttons), parameterised queries only, hardened sessions, env/persisted
secret key, FK enforcement, input validation & sanitisation.
"""
import os
import re
import csv
import html
import io
import math
import secrets
import sqlite3
from datetime import datetime, timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, redirect, render_template,
                   request, session, url_for, send_file, Response,
                   send_from_directory)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "ambulance.db")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
ALLOWED_EXTS = {"jpg", "jpeg", "png", "webp", "pdf"}
MAX_UPLOAD_MB = 5

app = Flask(__name__)


def _secret_key():
    key = os.environ.get("AMBULANCE_SECRET_KEY")
    if key:
        return key
    path = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(path):
        with open(path) as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(path, "w") as f:
        f.write(key)
    os.chmod(path, 0o600)
    return key


app.config["SECRET_KEY"] = _secret_key()
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = False  # set True behind HTTPS
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
app.config["UPLOAD_FOLDER"] = UPLOAD_DIR
os.makedirs(UPLOAD_DIR, exist_ok=True)

INCIDENT_STATUSES = ["reported", "dispatched", "on_scene", "en_route", "completed", "cancelled"]
STATUS_FLOW = ["reported", "dispatched", "on_scene", "en_route", "completed"]
STATUS_LABELS = {"reported": "Reported", "dispatched": "Dispatched",
                 "on_scene": "On Scene", "en_route": "En Route to Hospital",
                 "completed": "Completed", "cancelled": "Cancelled"}
STATUS_NEXT = {"reported": "dispatched", "dispatched": "on_scene",
               "on_scene": "en_route", "en_route": "completed"}
STATUS_TS_COL = {"dispatched": "dispatched_at", "on_scene": "on_scene_at",
                 "en_route": "en_route_at", "completed": "completed_at"}
PRIORITIES = ["critical", "high", "medium", "low"]
INCIDENT_TYPES = ["Road Accident", "Cardiac", "Respiratory", "Trauma",
                  "Fire / Burns", "Obstetric", "Paediatric", "Stroke",
                  "Overdose", "Other"]
AMB_STATUSES = ["available", "on_call", "maintenance", "out_of_service"]
AMB_TYPES = ["BLS", "ALS", "ICU", "Neonatal", "Bike"]
ER_STATUSES = ["open", "busy", "divert", "closed"]
STAFF_ROLES = ["paramedic", "driver", "emt", "doctor"]
ROLES = ["super_admin", "admin", "dispatcher", "paramedic", "driver", "hospital_coordinator"]
ROLE_LABELS = {"super_admin": "Super Admin", "admin": "Admin",
               "dispatcher": "Dispatcher", "paramedic": "Paramedic",
               "driver": "Driver", "hospital_coordinator": "Hospital Coordinator"}
ADMIN_ROLES = ["super_admin", "admin"]
DISPATCH_ROLES = ["super_admin", "admin", "dispatcher"]
ALL_STAFF = ROLES
PHONE_RE = re.compile(r"^[\d\s+\-()]{7,20}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------- database
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    if not os.path.exists(DATABASE):
        db = sqlite3.connect(DATABASE)
        with open(os.path.join(BASE_DIR, "schema.sql")) as f:
            db.executescript(f.read())
        db.commit()
        db.close()


# ---------------------------------------------------------------- auth / roles
def current_user():
    if "user_id" not in session:
        return None
    db = get_db()
    try:
        return db.execute("SELECT * FROM users WHERE id = ?",
                          (session["user_id"],)).fetchone()
    except sqlite3.Error:
        return None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def roles_required(*roles):
    def deco(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None:
                flash("Please log in first.", "error")
                return redirect(url_for("login", next=request.path))
            if user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return deco


def admin_required(view):
    return roles_required("super_admin", "admin")(view)


# ---------------------------------------------------------------- CSRF
def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


@app.before_request
def validate_csrf():
    if request.method == "POST":
        token = request.form.get("csrf_token", "")
        if not token or token != session.get("_csrf"):
            abort(403)


@app.context_processor
def inject_globals():
    user = current_user()
    unread = 0
    if user:
        try:
            db = get_db()
            unread = db.execute(
                "SELECT COUNT(*) n FROM notifications WHERE user_id=? AND is_read=0",
                (user["id"],)).fetchone()["n"]
        except sqlite3.Error:
            unread = 0
    return {"user": user, "csrf_token": csrf_token(), "unread_notifs": unread,
            "STATUS_LABELS": STATUS_LABELS, "STATUS_FLOW": STATUS_FLOW,
            "PRIORITIES": PRIORITIES, "INCIDENT_TYPES": INCIDENT_TYPES,
            "ROLE_LABELS": ROLE_LABELS, "ROLES": ROLES,
            "AMB_STATUSES": AMB_STATUSES, "ER_STATUSES": ER_STATUSES,
            "service_name": get_setting("service_name", "RapidResponse EMS"),
            "emergency_number": get_setting("emergency_number", "1122")}


# ---------------------------------------------------------------- helpers
def get_setting(key, default=""):
    try:
        row = get_db().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default
    except sqlite3.Error:
        return default


def audit(action, entity="", entity_id=None, detail=""):
    db = get_db()
    user = current_user()
    try:
        db.execute(
            "INSERT INTO audit_log (user_id, user_email, action, entity, entity_id, detail)"
            " VALUES (?,?,?,?,?,?)",
            (user["id"] if user else None, user["email"] if user else "anonymous",
             action, entity, entity_id, detail[:500]))
        db.commit()
    except sqlite3.Error:
        pass


def notify(user_id=None, role=None, title="", message="", link=""):
    db = get_db()
    try:
        if user_id:
            db.execute("INSERT INTO notifications (user_id, role, title, message, link)"
                       " VALUES (?,?,?,?,?)", (user_id, role or "", title, message, link))
        elif role:
            for u in db.execute("SELECT id FROM users WHERE role=?", (role,)).fetchall():
                db.execute("INSERT INTO notifications (user_id, role, title, message, link)"
                           " VALUES (?,?,?,?,?)", (u["id"], role, title, message, link))
        db.commit()
    except sqlite3.Error:
        pass


def notify_roles(roles, title, message, link=""):
    for r in roles:
        notify(role=r, title=title, message=message, link=link)


def clean(s, limit=200):
    return (s or "").strip()[:limit]


def to_int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def paginate(query, params, page, per_page=10, order=""):
    db = get_db()
    params = list(params)
    total = db.execute(f"SELECT COUNT(*) n FROM ({query})", params).fetchone()["n"]
    pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page, pages))
    rows = db.execute(query + order + " LIMIT ? OFFSET ?",
                      params + [per_page, (page - 1) * per_page]).fetchall()
    return rows, page, pages, total


def parse_dt(s):
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def minutes_between(a, b):
    da, db_ = parse_dt(a), parse_dt(b)
    if not da or not db_:
        return None
    return round((db_ - da).total_seconds() / 60, 1)


def fmt_mins(m):
    if m is None:
        return "—"
    if m < 60:
        return f"{m:g} min"
    return f"{int(m // 60)}h {int(m % 60)}m"


def incident_with_names(db, incident_id):
    return db.execute(
        "SELECT i.*, a.unit_number AS amb_unit, h.name AS hosp_name,"
        " u.name AS reporter_name FROM incidents i"
        " LEFT JOIN ambulances a ON a.id = i.ambulance_id"
        " LEFT JOIN hospitals h ON h.id = i.hospital_id"
        " LEFT JOIN users u ON u.id = i.reported_by"
        " WHERE i.id = ?", (incident_id,)).fetchone()


def user_can_act_on_incident(user, inc):
    """Who may advance / dispatch an incident (backend rule)."""
    if user["role"] in DISPATCH_ROLES:
        return True
    if user["role"] in ("paramedic", "driver"):
        if inc["ambulance_id"] is None:
            return False
        db = get_db()
        row = db.execute(
            "SELECT id FROM staff WHERE user_id=? AND ambulance_id=?",
            (user["id"], inc["ambulance_id"])).fetchone()
        return row is not None
    return False


# ---- SVG charts (server-rendered from live DB data, no CDN) ----
def svg_bars(labels, values, title="", color="#dc2626", width=560, height=220):
    if not values:
        return ""
    vmax = max(values) or 1
    bw = width / max(len(values), 1)
    # Chars that fit in one bar slot at font-size 10 (~5.6px/char),
    # leaving a few px gap to the neighbouring label.
    budget = max(6, int((bw - 8) / 5.6))

    def fit_label(lab):
        """1-2 lines that fit the slot: whole label, else a two-line
        split at the space nearest the middle, else truncated."""
        if len(lab) <= budget:
            return [lab]
        if " " in lab:
            mid = len(lab) / 2
            cut = min((i for i, ch in enumerate(lab) if ch == " "),
                      key=lambda i: abs(i - mid))
            a, b = lab[:cut], lab[cut + 1:]
            if len(a) <= budget and len(b) <= budget:
                return [a, b]
        return [lab[: max(1, budget - 1)] + "…"]

    bars = []
    for i, (lab, val) in enumerate(zip(labels, values)):
        h = max(2, (val / vmax) * (height - 50))
        x = i * bw + 6
        cx = x + (bw - 12) / 2
        lines = fit_label(lab)
        label_svg = "".join(
            f'<text x="{cx:.0f}" y="{height - 10 - (len(lines) - 1 - j) * 12}" '
            f'text-anchor="middle" font-size="10" fill="currentColor">{html.escape(line)}</text>'
            for j, line in enumerate(lines))
        bars.append(
            f'<g><title>{html.escape(lab)}</title>'
            f'<rect x="{x:.0f}" y="{height - 30 - h:.0f}" width="{bw - 12:.0f}" height="{h:.0f}" rx="4" fill="{color}"/>'
            f'<text x="{cx:.0f}" y="{height - 34 - h:.0f}" text-anchor="middle" font-size="11" fill="currentColor">{val}</text>'
            + label_svg + "</g>")
    # No inner title text: every call site already renders its own <h2>
    # heading above the chart, so an in-svg title only duplicated it.
    return (f'<svg viewBox="0 0 {width} {height}" class="chart" role="img" aria-label="{html.escape(title)}">'
            + "".join(bars) + "</svg>")


def svg_donut(parts, title="", size=220, centre_label="incidents"):
    total = sum(v for _, v, _ in parts) or 1
    cx = cy = size // 2
    r = 80
    out, angle, legend = [], -90.0, []
    for label, val, color in parts:
        frac = val / total
        a0, a1 = angle, angle + frac * 360
        x0, y0 = cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0))
        x1, y1 = cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1))
        large = 1 if frac > 0.5 else 0
        if frac > 0:
            out.append(f'<path d="M {x0:.1f} {y0:.1f} A {r} {r} 0 {large} 1 {x1:.1f} {y1:.1f} '
                       f'L {cx} {cy} Z" fill="{color}"/>')
        legend.append(f'<span class="legend-item"><i style="background:{color}"></i>{label}: {val}</span>')
        angle = a1
    hole = f'<circle cx="{cx}" cy="{cy}" r="52" fill="var(--surface)"/>'
    centre = (f'<text x="{cx}" y="{cy - 4}" text-anchor="middle" font-size="20" font-weight="700" fill="currentColor">{total}</text>'
              f'<text x="{cx}" y="{cy + 14}" text-anchor="middle" font-size="11" fill="currentColor">{centre_label}</text>')
    # No inner title text: every call site already renders its own <h2>
    # heading above the chart, so an in-svg title only duplicated it
    # (same fix as svg_bars). The title stays as the svg aria-label.
    return (f'<div class="donut-wrap"><svg viewBox="0 0 {size} {size}" class="chart" role="img" aria-label="{html.escape(title)}">'
            + "".join(out) + hole + centre + "</svg>"
            f'<div class="legend">{"".join(legend)}</div></div>')


def response_stats(db):
    """Average dispatch / arrival / total times (minutes) by priority, from real rows."""
    rows = db.execute(
        "SELECT priority, reported_at, dispatched_at, on_scene_at, completed_at"
        " FROM incidents WHERE status IN ('dispatched','on_scene','en_route','completed')"
        " AND reported_at IS NOT NULL").fetchall()
    stats = {}
    for prio in PRIORITIES:
        d, a, t = [], [], []
        for r in rows:
            if r["priority"] != prio:
                continue
            m = minutes_between(r["reported_at"], r["dispatched_at"])
            if m is not None:
                d.append(m)
            m = minutes_between(r["dispatched_at"], r["on_scene_at"])
            if m is not None:
                a.append(m)
            m = minutes_between(r["reported_at"], r["completed_at"])
            if m is not None:
                t.append(m)
        avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None
        stats[prio] = {"dispatch": avg(d), "arrival": avg(a), "total": avg(t),
                       "n": len(d)}
    return stats


@app.errorhandler(404)
def err_404(e):
    return render_template("error.html", code=404, message="That page does not exist."), 404


@app.errorhandler(403)
def err_403(e):
    return render_template("error.html", code=403,
                           message="You do not have permission to do that."), 403


@app.errorhandler(413)
def err_413(e):
    return render_template("error.html", code=413,
                           message="That file is too large (5 MB maximum)."), 413


@app.errorhandler(500)
def err_500(e):
    return render_template("error.html", code=500,
                           message="Something went wrong on our side. Please try again."), 500


# ---------------------------------------------------------------- public pages
@app.route("/")
def index():
    db = get_db()
    total = db.execute("SELECT COUNT(*) n FROM incidents").fetchone()["n"]
    active = db.execute(
        "SELECT COUNT(*) n FROM incidents WHERE status IN ('reported','dispatched','on_scene','en_route')").fetchone()["n"]
    available = db.execute(
        "SELECT COUNT(*) n FROM ambulances WHERE status='available'").fetchone()["n"]
    beds = db.execute("SELECT COALESCE(SUM(available_beds),0) n FROM hospitals").fetchone()["n"]
    recent = db.execute(
        "SELECT i.*, h.name AS hosp_name FROM incidents i"
        " LEFT JOIN hospitals h ON h.id=i.hospital_id"
        " ORDER BY i.reported_at DESC LIMIT 5").fetchall()
    return render_template("index.html", total=total, active=active,
                           available=available, beds=beds, recent=recent)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?",
                          (email,)).fetchone()
        if user and user["is_active"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session.permanent = True
            session["_csrf"] = secrets.token_hex(16)
            audit("login", "user", user["id"], f"{user['email']} logged in")
            nxt = request.args.get("next") or url_for("dashboard")
            return redirect(nxt if nxt.startswith("/") else url_for("dashboard"))
        return render_template("login.html", error="Wrong email or password, or account disabled.")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


# ---------------------------------------------------------------- dashboard
@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    me = current_user()
    counts = {}
    for s in INCIDENT_STATUSES:
        counts[s] = db.execute("SELECT COUNT(*) n FROM incidents WHERE status=?", (s,)).fetchone()["n"]
    total_inc = sum(counts.values())
    fleet = {s: db.execute("SELECT COUNT(*) n FROM ambulances WHERE status=?", (s,)).fetchone()["n"]
             for s in AMB_STATUSES}
    beds_avail = db.execute("SELECT COALESCE(SUM(available_beds),0) n FROM hospitals").fetchone()["n"]
    beds_total = db.execute("SELECT COALESCE(SUM(total_beds),0) n FROM hospitals").fetchone()["n"]
    # My incidents: assigned crew see their unit's incidents; others see newest active.
    my_incidents = []
    if me["role"] in ("paramedic", "driver"):
        row = db.execute("SELECT ambulance_id FROM staff WHERE user_id=?", (me["id"],)).fetchone()
        if row and row["ambulance_id"]:
            my_incidents = db.execute(
                "SELECT i.*, h.name AS hosp_name FROM incidents i"
                " LEFT JOIN hospitals h ON h.id=i.hospital_id"
                " WHERE i.ambulance_id=? AND i.status IN ('dispatched','on_scene','en_route')"
                " ORDER BY i.reported_at DESC", (row["ambulance_id"],)).fetchall()
    elif me["role"] == "hospital_coordinator" and me["hospital_id"]:
        my_incidents = db.execute(
            "SELECT i.*, h.name AS hosp_name FROM incidents i"
            " LEFT JOIN hospitals h ON h.id=i.hospital_id"
            " WHERE i.hospital_id=? AND i.status IN ('en_route','completed')"
            " ORDER BY i.reported_at DESC LIMIT 10", (me["hospital_id"],)).fetchall()
    active = db.execute(
        "SELECT i.*, a.unit_number AS amb_unit, h.name AS hosp_name FROM incidents i"
        " LEFT JOIN ambulances a ON a.id=i.ambulance_id"
        " LEFT JOIN hospitals h ON h.id=i.hospital_id"
        " WHERE i.status IN ('reported','dispatched','on_scene','en_route')"
        " ORDER BY CASE i.priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1"
        " WHEN 'medium' THEN 2 ELSE 3 END, i.reported_at DESC LIMIT 8").fetchall()
    by_type = db.execute(
        "SELECT incident_type, COUNT(*) n FROM incidents GROUP BY incident_type ORDER BY n DESC").fetchall()
    by_prio = db.execute(
        "SELECT priority, COUNT(*) n FROM incidents GROUP BY priority").fetchall()
    stats = response_stats(db)
    feed = db.execute(
        "SELECT * FROM audit_log ORDER BY created_at DESC, id DESC LIMIT 8").fetchall()
    donut_parts = [(STATUS_LABELS[s], counts[s],
                    {"reported": "#f59e0b", "dispatched": "#3b82f6", "on_scene": "#8b5cf6",
                     "en_route": "#0ea5e9", "completed": "#16a34a", "cancelled": "#64748b"}[s])
                   for s in INCIDENT_STATUSES if counts[s] > 0]
    bars = svg_bars([r["incident_type"] for r in by_type],
                    [r["n"] for r in by_type], "Incidents by type", "#dc2626")
    donut = svg_donut(donut_parts, "Incidents by status") if donut_parts else ""
    return render_template("dashboard.html", me=me, counts=counts, total_inc=total_inc,
                           fleet=fleet, beds_avail=beds_avail, beds_total=beds_total,
                           active=active, my_incidents=my_incidents, stats=stats,
                           feed=feed, bars=bars, donut=donut)


# ---------------------------------------------------------------- incidents
@app.route("/incidents")
@login_required
def incidents():
    db = get_db()
    me = current_user()
    q = clean(request.args.get("q", ""), 100)
    status = request.args.get("status", "")
    prio = request.args.get("priority", "")
    itype = request.args.get("type", "")
    sort = request.args.get("sort", "reported_at")
    direction = "DESC" if request.args.get("dir", "desc") == "desc" else "ASC"
    allowed = {"reported_at": "i.reported_at", "priority": "i.priority",
               "status": "i.status", "ref": "i.ref", "caller_name": "i.caller_name"}
    order_col = allowed.get(sort, "i.reported_at")
    where, params = [], []
    if me["role"] in ("paramedic", "driver"):
        row = db.execute("SELECT ambulance_id FROM staff WHERE user_id=?", (me["id"],)).fetchone()
        if row and row["ambulance_id"]:
            where.append("i.ambulance_id = ?")
            params.append(row["ambulance_id"])
        else:
            where.append("1 = 0")
    if me["role"] == "hospital_coordinator" and me["hospital_id"]:
        where.append("i.hospital_id = ?")
        params.append(me["hospital_id"])
    if q:
        like = "%" + q + "%"
        where.append("(i.ref LIKE ? OR i.caller_name LIKE ? OR i.location LIKE ?"
                     " OR i.incident_type LIKE ? OR i.area LIKE ?)")
        params += [like] * 5
    if status in INCIDENT_STATUSES:
        where.append("i.status = ?")
        params.append(status)
    if prio in PRIORITIES:
        where.append("i.priority = ?")
        params.append(prio)
    if itype in INCIDENT_TYPES:
        where.append("i.incident_type = ?")
        params.append(itype)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    base = ("SELECT i.*, a.unit_number AS amb_unit, h.name AS hosp_name FROM incidents i"
            " LEFT JOIN ambulances a ON a.id=i.ambulance_id"
            " LEFT JOIN hospitals h ON h.id=i.hospital_id" + where_sql)
    page = to_int(request.args.get("page"), 1) or 1
    rows, page, pages, total = paginate(base, params, page, 10,
                                        f" ORDER BY {order_col} {direction}, i.id DESC")
    return render_template("incidents.html", rows=rows, page=page, pages=pages,
                           total=total, q=q, status=status, prio=prio, itype=itype,
                           sort=sort, direction=direction.lower())


def next_ref(db):
    row = db.execute(
        "SELECT MAX(CAST(SUBSTR(ref, 10) AS INTEGER)) AS n FROM incidents"
        " WHERE ref LIKE 'INC-2026-%'").fetchone()
    return "INC-2026-%04d" % ((row["n"] or 0) + 1)


@app.route("/incident/new", methods=["GET", "POST"])
@roles_required(*DISPATCH_ROLES)
def incident_new():
    db = get_db()
    me = current_user()
    if request.method == "POST":
        caller = clean(request.form.get("caller_name"), 100)
        phone = clean(request.form.get("caller_phone"), 20)
        location = clean(request.form.get("location"), 200)
        area = clean(request.form.get("area"), 100)
        itype = request.form.get("incident_type", "")
        prio = request.form.get("priority", "medium")
        desc = clean(request.form.get("description"), 1000)
        patients = to_int(request.form.get("patients"), 1) or 1
        error = None
        if not caller or not phone or not location:
            error = "Caller name, phone and location are required."
        elif not PHONE_RE.match(phone):
            error = "Enter a valid phone number (7–20 digits, + - ( ) allowed)."
        elif itype not in INCIDENT_TYPES:
            error = "Choose a valid incident type."
        elif prio not in PRIORITIES:
            error = "Choose a valid priority."
        elif patients < 1 or patients > 50:
            error = "Patients must be between 1 and 50."
        if error:
            return render_template("incident_form.html", error=error, incident=None,
                                   form=request.form)
        ref = next_ref(db)
        cur = db.execute(
            "INSERT INTO incidents (ref, caller_name, caller_phone, location, area,"
            " incident_type, priority, description, patients, reported_by)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (ref, caller, phone, location, area, itype, prio, desc, patients, me["id"]))
        iid = cur.lastrowid
        db.execute("INSERT INTO incident_timeline (incident_id, status, note, actor_id, actor_name)"
                   " VALUES (?,?,?,?,?)",
                   (iid, "reported", f"Emergency call received from {caller}.", me["id"], me["name"]))
        db.commit()
        audit("incident_create", "incident", iid, f"{ref}: {itype} ({prio}) at {location}")
        notify_roles(["super_admin", "admin", "dispatcher"], "New incident reported",
                     f"{ref}: {itype} ({prio}) — {location}.", url_for("incident_detail", incident_id=iid))
        flash(f"Incident {ref} reported.", "ok")
        return redirect(url_for("incident_detail", incident_id=iid))
    return render_template("incident_form.html", incident=None, form={})


@app.route("/incident/<int:incident_id>")
@login_required
def incident_detail(incident_id):
    db = get_db()
    me = current_user()
    inc = incident_with_names(db, incident_id)
    if not inc:
        abort(404)
    if me["role"] in ("paramedic", "driver"):
        row = db.execute("SELECT ambulance_id FROM staff WHERE user_id=?", (me["id"],)).fetchone()
        if not row or row["ambulance_id"] != inc["ambulance_id"]:
            abort(403)
    if me["role"] == "hospital_coordinator" and me["hospital_id"] and inc["hospital_id"] != me["hospital_id"]:
        abort(403)
    timeline = db.execute(
        "SELECT * FROM incident_timeline WHERE incident_id=? ORDER BY created_at, id",
        (incident_id,)).fetchall()
    attachments = db.execute(
        "SELECT * FROM incident_attachments WHERE incident_id=? ORDER BY id DESC",
        (incident_id,)).fetchall()
    ambulances = db.execute(
        "SELECT * FROM ambulances WHERE status='available' ORDER BY unit_number").fetchall()
    hospitals = db.execute("SELECT * FROM hospitals ORDER BY name").fetchall()
    crew = db.execute(
        "SELECT * FROM staff WHERE ambulance_id=? AND status='on_duty'",
        (inc["ambulance_id"],)).fetchall() if inc["ambulance_id"] else []
    can_act = user_can_act_on_incident(me, inc)
    times = {"dispatch": minutes_between(inc["reported_at"], inc["dispatched_at"]),
             "arrival": minutes_between(inc["dispatched_at"], inc["on_scene_at"]),
             "transport": minutes_between(inc["on_scene_at"], inc["en_route_at"]),
             "total": minutes_between(inc["reported_at"], inc["completed_at"])}
    return render_template("incident.html", inc=inc, timeline=timeline,
                           attachments=attachments, ambulances=ambulances,
                           hospitals=hospitals, crew=crew, can_act=can_act,
                           times=times, fmt_mins=fmt_mins)


@app.route("/incident/<int:incident_id>/dispatch", methods=["POST"])
@login_required
def incident_dispatch(incident_id):
    db = get_db()
    me = current_user()
    inc = incident_with_names(db, incident_id)
    if not inc:
        abort(404)
    if me["role"] not in DISPATCH_ROLES:
        abort(403)
    if inc["status"] != "reported":
        flash("Only a reported incident can be dispatched.", "error")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    amb_id = to_int(request.form.get("ambulance_id"))
    hosp_id = to_int(request.form.get("hospital_id"))
    amb = db.execute("SELECT * FROM ambulances WHERE id=?", (amb_id,)).fetchone() if amb_id else None
    hosp = db.execute("SELECT * FROM hospitals WHERE id=?", (hosp_id,)).fetchone() if hosp_id else None
    if not amb:
        flash("Choose an ambulance to dispatch.", "error")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    if amb["status"] != "available":
        flash(f"{amb['unit_number']} is {amb['status']} — pick an available unit.", "error")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    if hosp and hosp["er_status"] == "closed":
        flash(f"{hosp['name']} ER is closed — pick another hospital.", "error")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.execute("UPDATE incidents SET status='dispatched', ambulance_id=?, hospital_id=?,"
               " dispatched_at=? WHERE id=?", (amb["id"], hosp["id"] if hosp else None, now, incident_id))
    db.execute("UPDATE ambulances SET status='on_call' WHERE id=?", (amb["id"],))
    db.execute("INSERT INTO incident_timeline (incident_id, status, note, actor_id, actor_name, created_at)"
               " VALUES (?,?,?,?,?,?)",
               (incident_id, "dispatched",
                f"Unit {amb['unit_number']} dispatched" + (f" → {hosp['name']}" if hosp else "") + ".",
                me["id"], me["name"], now))
    db.commit()
    audit("dispatch", "incident", incident_id, f"{inc['ref']}: {amb['unit_number']} dispatched")
    for s in db.execute("SELECT user_id FROM staff WHERE ambulance_id=? AND user_id IS NOT NULL",
                        (amb["id"],)).fetchall():
        notify(user_id=s["user_id"], title="Dispatch assigned",
               message=f"You are assigned to {inc['ref']} on {amb['unit_number']}.",
               link=url_for("incident_detail", incident_id=incident_id))
    notify_roles(["super_admin", "admin"], "Incident dispatched",
                 f"{inc['ref']} — {amb['unit_number']} on the way.",
                 url_for("incident_detail", incident_id=incident_id))
    flash(f"{amb['unit_number']} dispatched to {inc['ref']}.", "ok")
    return redirect(url_for("incident_detail", incident_id=incident_id))


@app.route("/incident/<int:incident_id>/status", methods=["POST"])
@login_required
def incident_status(incident_id):
    db = get_db()
    me = current_user()
    inc = incident_with_names(db, incident_id)
    if not inc:
        abort(404)
    if not user_can_act_on_incident(me, inc):
        abort(403)
    target = request.form.get("target", "")
    if target == "cancel":
        if inc["status"] in ("completed", "cancelled"):
            flash("This incident is already closed.", "error")
        else:
            reason = clean(request.form.get("reason"), 200) or "Cancelled by dispatcher."
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            db.execute("UPDATE incidents SET status='cancelled', cancelled_reason=? WHERE id=?",
                       (reason, incident_id))
            if inc["ambulance_id"]:
                db.execute("UPDATE ambulances SET status='available' WHERE id=? AND status='on_call'",
                           (inc["ambulance_id"],))
            db.execute("INSERT INTO incident_timeline (incident_id, status, note, actor_id, actor_name, created_at)"
                       " VALUES (?,?,?,?,?,?)",
                       (incident_id, "cancelled", f"Cancelled: {reason}", me["id"], me["name"], now))
            db.commit()
            audit("incident_cancel", "incident", incident_id, f"{inc['ref']}: {reason}")
            flash(f"{inc['ref']} cancelled.", "ok")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    if target not in STATUS_NEXT.values():
        flash("Invalid status change.", "error")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    expected = STATUS_NEXT.get(inc["status"])
    if target != expected:
        flash(f"Cannot move from {STATUS_LABELS[inc['status']]} to {STATUS_LABELS.get(target, target)}."
              f" Next step is {STATUS_LABELS[expected]}." if expected else
              "This incident is already closed.", "error")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    col = STATUS_TS_COL[target]
    db.execute(f"UPDATE incidents SET status=?, {col}=? WHERE id=?", (target, now, incident_id))
    note = {"on_scene": "Crew arrived on scene.",
            "en_route": "Patient loaded, en route to hospital.",
            "completed": "Patient handed over at receiving hospital."}.get(target, "")
    db.execute("INSERT INTO incident_timeline (incident_id, status, note, actor_id, actor_name, created_at)"
               " VALUES (?,?,?,?,?,?)", (incident_id, target, note, me["id"], me["name"], now))
    if target == "completed" and inc["ambulance_id"]:
        db.execute("UPDATE ambulances SET status='available' WHERE id=?", (inc["ambulance_id"],))
        if inc["hospital_id"]:
            db.execute("UPDATE hospitals SET available_beds = MAX(0, available_beds - 1) WHERE id=?",
                       (inc["hospital_id"],))
    db.commit()
    audit("status_change", "incident", incident_id,
          f"{inc['ref']}: {inc['status']} → {target}")
    if target == "en_route" and inc["hospital_id"]:
        notify_roles(["hospital_coordinator"], "Incoming patient",
                     f"{inc['ref']} en route — ETA shortly.", url_for("incident_detail", incident_id=incident_id))
    flash(f"{inc['ref']} is now {STATUS_LABELS[target]}.", "ok")
    return redirect(url_for("incident_detail", incident_id=incident_id))


@app.route("/incident/<int:incident_id>/edit", methods=["GET", "POST"])
@roles_required(*DISPATCH_ROLES)
def incident_edit(incident_id):
    db = get_db()
    me = current_user()
    inc = incident_with_names(db, incident_id)
    if not inc:
        abort(404)
    if inc["status"] in ("completed", "cancelled"):
        flash("Closed incidents cannot be edited.", "error")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    if request.method == "POST":
        caller = clean(request.form.get("caller_name"), 100)
        phone = clean(request.form.get("caller_phone"), 20)
        location = clean(request.form.get("location"), 200)
        area = clean(request.form.get("area"), 100)
        itype = request.form.get("incident_type", "")
        prio = request.form.get("priority", "medium")
        desc = clean(request.form.get("description"), 1000)
        patients = to_int(request.form.get("patients"), 1) or 1
        error = None
        if not caller or not phone or not location:
            error = "Caller name, phone and location are required."
        elif not PHONE_RE.match(phone):
            error = "Enter a valid phone number."
        elif itype not in INCIDENT_TYPES or prio not in PRIORITIES:
            error = "Choose a valid type and priority."
        elif patients < 1 or patients > 50:
            error = "Patients must be between 1 and 50."
        if error:
            return render_template("incident_form.html", error=error, incident=inc,
                                   form=request.form)
        db.execute("UPDATE incidents SET caller_name=?, caller_phone=?, location=?, area=?,"
                   " incident_type=?, priority=?, description=?, patients=? WHERE id=?",
                   (caller, phone, location, area, itype, prio, desc, patients, incident_id))
        db.commit()
        audit("incident_edit", "incident", incident_id, f"{inc['ref']} details updated")
        flash(f"{inc['ref']} updated.", "ok")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    return render_template("incident_form.html", incident=inc, form=inc)


@app.route("/incident/<int:incident_id>/delete", methods=["POST"])
@roles_required("super_admin", "admin")
def incident_delete(incident_id):
    db = get_db()
    inc = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
    if not inc:
        abort(404)
    if inc["status"] in ("dispatched", "on_scene", "en_route"):
        flash("Cannot delete an active incident — cancel it first.", "error")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    db.execute("DELETE FROM incidents WHERE id=?", (incident_id,))
    db.commit()
    audit("incident_delete", "incident", incident_id, f"{inc['ref']} deleted")
    flash(f"{inc['ref']} deleted.", "ok")
    return redirect(url_for("incidents"))


@app.route("/incident/<int:incident_id>/upload", methods=["POST"])
@login_required
def incident_upload(incident_id):
    db = get_db()
    me = current_user()
    inc = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
    if not inc:
        abort(404)
    if not user_can_act_on_incident(me, inc):
        abort(403)
    f = request.files.get("file")
    if not f or not f.filename:
        flash("Choose a file to upload.", "error")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    if ext not in ALLOWED_EXTS:
        flash("Only JPG, PNG, WebP images and PDF files are allowed.", "error")
        return redirect(url_for("incident_detail", incident_id=incident_id))
    safe = secure_filename(f.filename)
    stored = f"{incident_id}_{secrets.token_hex(6)}_{safe}"
    f.save(os.path.join(UPLOAD_DIR, stored))
    db.execute("INSERT INTO incident_attachments (incident_id, filename, stored_name, uploaded_by)"
               " VALUES (?,?,?,?)", (incident_id, safe, stored, me["id"]))
    db.commit()
    audit("upload", "incident", incident_id, f"Attachment uploaded: {safe}")
    flash(f"Uploaded {safe}.", "ok")
    return redirect(url_for("incident_detail", incident_id=incident_id))


@app.route("/uploads/<filename>")
@login_required
def uploaded_file(filename):
    if ".." in filename or "/" in filename:
        abort(404)
    return send_from_directory(UPLOAD_DIR, filename)


# ---------------------------------------------------------------- fleet
@app.route("/fleet")
@login_required
def fleet():
    db = get_db()
    q = clean(request.args.get("q", ""), 100)
    status = request.args.get("status", "")
    vtype = request.args.get("type", "")
    sort = request.args.get("sort", "unit_number")
    direction = "DESC" if request.args.get("dir", "desc") == "desc" else "ASC"
    allowed = {"unit_number": "unit_number", "status": "status",
               "vehicle_type": "vehicle_type", "odometer_km": "odometer_km"}
    order_col = allowed.get(sort, "unit_number")
    where, params = [], []
    if q:
        like = "%" + q + "%"
        where.append("(unit_number LIKE ? OR make_model LIKE ? OR plate_number LIKE ? OR base_station LIKE ?)")
        params += [like] * 4
    if status in AMB_STATUSES:
        where.append("status = ?")
        params.append(status)
    if vtype in AMB_TYPES:
        where.append("vehicle_type = ?")
        params.append(vtype)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    page = to_int(request.args.get("page"), 1) or 1
    rows, page, pages, total = paginate(
        "SELECT a.*, (SELECT COUNT(*) FROM staff s WHERE s.ambulance_id=a.id) AS crew_n,"
        " (SELECT COUNT(*) FROM incidents i WHERE i.ambulance_id=a.id AND i.status IN"
        " ('dispatched','on_scene','en_route')) AS active_n FROM ambulances a" + where_sql,
        params, page, 10, f" ORDER BY {order_col} {direction}")
    return render_template("fleet.html", rows=rows, page=page, pages=pages,
                           total=total, q=q, status=status, vtype=vtype,
                           sort=sort, direction=direction.lower())


@app.route("/fleet/new", methods=["GET", "POST"])
@roles_required("super_admin", "admin")
def fleet_new():
    db = get_db()
    if request.method == "POST":
        unit = clean(request.form.get("unit_number"), 20).upper()
        vtype = request.form.get("vehicle_type", "BLS")
        model = clean(request.form.get("make_model"), 100)
        plate = clean(request.form.get("plate_number"), 20)
        base = clean(request.form.get("base_station"), 100)
        odo = to_int(request.form.get("odometer_km"), 0) or 0
        service = clean(request.form.get("last_service"), 10)
        error = None
        if not unit:
            error = "Unit number is required (e.g. AMB-107)."
        elif vtype not in AMB_TYPES:
            error = "Choose a valid vehicle type."
        elif odo < 0:
            error = "Odometer cannot be negative."
        elif db.execute("SELECT id FROM ambulances WHERE unit_number=?", (unit,)).fetchone():
            error = f"Unit {unit} already exists."
        if error:
            return render_template("fleet_form.html", error=error, amb=None, form=request.form)
        cur = db.execute(
            "INSERT INTO ambulances (unit_number, vehicle_type, make_model, plate_number,"
            " base_station, odometer_km, last_service) VALUES (?,?,?,?,?,?,?)",
            (unit, vtype, model, plate, base, odo, service))
        db.commit()
        audit("fleet_create", "ambulance", cur.lastrowid, f"{unit} added to fleet")
        flash(f"Ambulance {unit} added.", "ok")
        return redirect(url_for("fleet"))
    return render_template("fleet_form.html", amb=None, form={})


@app.route("/fleet/<int:amb_id>")
@login_required
def fleet_detail(amb_id):
    db = get_db()
    amb = db.execute("SELECT * FROM ambulances WHERE id=?", (amb_id,)).fetchone()
    if not amb:
        abort(404)
    crew = db.execute("SELECT * FROM staff WHERE ambulance_id=? ORDER BY name", (amb_id,)).fetchall()
    history = db.execute(
        "SELECT i.*, h.name AS hosp_name FROM incidents i"
        " LEFT JOIN hospitals h ON h.id=i.hospital_id"
        " WHERE i.ambulance_id=? ORDER BY i.reported_at DESC LIMIT 10", (amb_id,)).fetchall()
    return render_template("fleet_detail.html", amb=amb, crew=crew, history=history)


@app.route("/fleet/<int:amb_id>/edit", methods=["GET", "POST"])
@roles_required("super_admin", "admin")
def fleet_edit(amb_id):
    db = get_db()
    amb = db.execute("SELECT * FROM ambulances WHERE id=?", (amb_id,)).fetchone()
    if not amb:
        abort(404)
    if request.method == "POST":
        vtype = request.form.get("vehicle_type", "BLS")
        model = clean(request.form.get("make_model"), 100)
        plate = clean(request.form.get("plate_number"), 20)
        base = clean(request.form.get("base_station"), 100)
        odo = to_int(request.form.get("odometer_km"), 0) or 0
        service = clean(request.form.get("last_service"), 10)
        notes = clean(request.form.get("notes"), 500)
        if vtype not in AMB_TYPES or odo < 0:
            return render_template("fleet_form.html", error="Check vehicle type and odometer.",
                                   amb=amb, form=request.form)
        db.execute("UPDATE ambulances SET vehicle_type=?, make_model=?, plate_number=?,"
                   " base_station=?, odometer_km=?, last_service=?, notes=? WHERE id=?",
                   (vtype, model, plate, base, odo, service, notes, amb_id))
        db.commit()
        audit("fleet_edit", "ambulance", amb_id, f"{amb['unit_number']} updated")
        flash(f"{amb['unit_number']} updated.", "ok")
        return redirect(url_for("fleet_detail", amb_id=amb_id))
    return render_template("fleet_form.html", amb=amb, form=amb)


@app.route("/fleet/<int:amb_id>/status", methods=["POST"])
@roles_required("super_admin", "admin", "dispatcher")
def fleet_status(amb_id):
    db = get_db()
    amb = db.execute("SELECT * FROM ambulances WHERE id=?", (amb_id,)).fetchone()
    if not amb:
        abort(404)
    new = request.form.get("status", "")
    if new not in AMB_STATUSES:
        flash("Invalid status.", "error")
        return redirect(url_for("fleet_detail", amb_id=amb_id))
    if new == "available" and amb["status"] == "on_call":
        active = db.execute(
            "SELECT COUNT(*) n FROM incidents WHERE ambulance_id=? AND status IN"
            " ('dispatched','on_scene','en_route')", (amb_id,)).fetchone()["n"]
        if active:
            flash(f"{amb['unit_number']} is on an active incident — it frees up when the incident completes.",
                  "error")
            return redirect(url_for("fleet_detail", amb_id=amb_id))
    db.execute("UPDATE ambulances SET status=? WHERE id=?", (new, amb_id))
    db.commit()
    audit("fleet_status", "ambulance", amb_id, f"{amb['unit_number']}: {amb['status']} → {new}")
    flash(f"{amb['unit_number']} is now {new.replace('_', ' ')}.", "ok")
    return redirect(url_for("fleet_detail", amb_id=amb_id))


@app.route("/fleet/<int:amb_id>/delete", methods=["POST"])
@roles_required("super_admin", "admin")
def fleet_delete(amb_id):
    db = get_db()
    amb = db.execute("SELECT * FROM ambulances WHERE id=?", (amb_id,)).fetchone()
    if not amb:
        abort(404)
    if amb["status"] == "on_call":
        flash("Cannot delete a unit that is on call.", "error")
        return redirect(url_for("fleet_detail", amb_id=amb_id))
    db.execute("DELETE FROM ambulances WHERE id=?", (amb_id,))
    db.commit()
    audit("fleet_delete", "ambulance", amb_id, f"{amb['unit_number']} deleted")
    flash(f"{amb['unit_number']} deleted.", "ok")
    return redirect(url_for("fleet"))


# ---------------------------------------------------------------- hospitals
@app.route("/hospitals")
@login_required
def hospitals():
    db = get_db()
    q = clean(request.args.get("q", ""), 100)
    er = request.args.get("er", "")
    sort = request.args.get("sort", "name")
    direction = "DESC" if request.args.get("dir", "desc") == "desc" else "ASC"
    allowed = {"name": "name", "available_beds": "available_beds",
               "er_status": "er_status", "total_beds": "total_beds"}
    order_col = allowed.get(sort, "name")
    where, params = [], []
    if q:
        like = "%" + q + "%"
        where.append("(name LIKE ? OR address LIKE ? OR specialties LIKE ?)")
        params += [like] * 3
    if er in ER_STATUSES:
        where.append("er_status = ?")
        params.append(er)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    page = to_int(request.args.get("page"), 1) or 1
    rows, page, pages, total = paginate(
        "SELECT h.*, (SELECT COUNT(*) FROM incidents i WHERE i.hospital_id=h.id"
        " AND i.status='en_route') AS incoming FROM hospitals h" + where_sql,
        params, page, 10, f" ORDER BY {order_col} {direction}")
    return render_template("hospitals.html", rows=rows, page=page, pages=pages,
                           total=total, q=q, er=er, sort=sort, direction=direction.lower())


@app.route("/hospital/new", methods=["GET", "POST"])
@roles_required("super_admin", "admin")
def hospital_new():
    db = get_db()
    if request.method == "POST":
        name = clean(request.form.get("name"), 150)
        address = clean(request.form.get("address"), 200)
        phone = clean(request.form.get("phone"), 20)
        er_phone = clean(request.form.get("er_phone"), 20)
        total = to_int(request.form.get("total_beds"), 0) or 0
        avail = to_int(request.form.get("available_beds"), 0) or 0
        icu = to_int(request.form.get("icu_beds"), 0) or 0
        er = request.form.get("er_status", "open")
        specs = clean(request.form.get("specialties"), 200)
        error = None
        if not name:
            error = "Hospital name is required."
        elif er not in ER_STATUSES:
            error = "Choose a valid ER status."
        elif min(total, avail, icu) < 0 or avail > total:
            error = "Bed numbers are invalid (available cannot exceed total)."
        if error:
            return render_template("hospital_form.html", error=error, hosp=None, form=request.form)
        cur = db.execute(
            "INSERT INTO hospitals (name, address, phone, er_phone, total_beds,"
            " available_beds, icu_beds, er_status, specialties) VALUES (?,?,?,?,?,?,?,?,?)",
            (name, address, phone, er_phone, total, avail, icu, er, specs))
        db.commit()
        audit("hospital_create", "hospital", cur.lastrowid, f"{name} added")
        flash(f"{name} added.", "ok")
        return redirect(url_for("hospitals"))
    return render_template("hospital_form.html", hosp=None, form={})


@app.route("/hospital/<int:hosp_id>")
@login_required
def hospital_detail(hosp_id):
    db = get_db()
    hosp = db.execute("SELECT * FROM hospitals WHERE id=?", (hosp_id,)).fetchone()
    if not hosp:
        abort(404)
    me = current_user()
    if me["role"] == "hospital_coordinator" and me["hospital_id"] != hosp_id:
        abort(403)
    incoming = db.execute(
        "SELECT i.*, a.unit_number AS amb_unit FROM incidents i"
        " LEFT JOIN ambulances a ON a.id=i.ambulance_id"
        " WHERE i.hospital_id=? AND i.status IN ('en_route','dispatched','on_scene')"
        " ORDER BY i.reported_at DESC", (hosp_id,)).fetchall()
    past = db.execute(
        "SELECT i.*, a.unit_number AS amb_unit FROM incidents i"
        " LEFT JOIN ambulances a ON a.id=i.ambulance_id"
        " WHERE i.hospital_id=? AND i.status='completed'"
        " ORDER BY i.completed_at DESC LIMIT 10", (hosp_id,)).fetchall()
    return render_template("hospital_detail.html", hosp=hosp, incoming=incoming, past=past)


@app.route("/hospital/<int:hosp_id>/edit", methods=["GET", "POST"])
@login_required
def hospital_edit(hosp_id):
    db = get_db()
    me = current_user()
    hosp = db.execute("SELECT * FROM hospitals WHERE id=?", (hosp_id,)).fetchone()
    if not hosp:
        abort(404)
    # Admins edit everything; a hospital coordinator edits only their own hospital's capacity.
    is_own = me["role"] == "hospital_coordinator" and me["hospital_id"] == hosp_id
    if me["role"] not in ADMIN_ROLES and not is_own:
        abort(403)
    if request.method == "POST":
        if is_own:
            avail = to_int(request.form.get("available_beds"), hosp["available_beds"])
            icu = to_int(request.form.get("icu_beds"), hosp["icu_beds"])
            er = request.form.get("er_status", hosp["er_status"])
            if avail is None or icu is None or avail < 0 or icu < 0 or avail > hosp["total_beds"] or er not in ER_STATUSES:
                return render_template("hospital_form.html", error="Check bed numbers and ER status.",
                                       hosp=hosp, form=request.form, own_only=True)
            db.execute("UPDATE hospitals SET available_beds=?, icu_beds=?, er_status=? WHERE id=?",
                       (avail, icu, er, hosp_id))
            db.commit()
            audit("hospital_capacity", "hospital", hosp_id,
                  f"{hosp['name']}: beds {avail}, ICU {icu}, ER {er}")
            flash("Capacity updated.", "ok")
            return redirect(url_for("hospital_detail", hosp_id=hosp_id))
        name = clean(request.form.get("name"), 150)
        address = clean(request.form.get("address"), 200)
        phone = clean(request.form.get("phone"), 20)
        er_phone = clean(request.form.get("er_phone"), 20)
        total = to_int(request.form.get("total_beds"), 0) or 0
        avail = to_int(request.form.get("available_beds"), 0) or 0
        icu = to_int(request.form.get("icu_beds"), 0) or 0
        er = request.form.get("er_status", "open")
        specs = clean(request.form.get("specialties"), 200)
        if not name or er not in ER_STATUSES or min(total, avail, icu) < 0 or avail > total:
            return render_template("hospital_form.html", error="Check the hospital details.",
                                   hosp=hosp, form=request.form)
        db.execute("UPDATE hospitals SET name=?, address=?, phone=?, er_phone=?, total_beds=?,"
                   " available_beds=?, icu_beds=?, er_status=?, specialties=? WHERE id=?",
                   (name, address, phone, er_phone, total, avail, icu, er, specs, hosp_id))
        db.commit()
        audit("hospital_edit", "hospital", hosp_id, f"{name} updated")
        flash(f"{name} updated.", "ok")
        return redirect(url_for("hospital_detail", hosp_id=hosp_id))
    return render_template("hospital_form.html", hosp=hosp, form=hosp,
                           own_only=is_own)


@app.route("/hospital/<int:hosp_id>/delete", methods=["POST"])
@roles_required("super_admin", "admin")
def hospital_delete(hosp_id):
    db = get_db()
    hosp = db.execute("SELECT * FROM hospitals WHERE id=?", (hosp_id,)).fetchone()
    if not hosp:
        abort(404)
    incoming = db.execute(
        "SELECT COUNT(*) n FROM incidents WHERE hospital_id=? AND status IN"
        " ('dispatched','on_scene','en_route')", (hosp_id,)).fetchone()["n"]
    if incoming:
        flash("Cannot delete a hospital with incoming patients.", "error")
        return redirect(url_for("hospital_detail", hosp_id=hosp_id))
    db.execute("DELETE FROM hospitals WHERE id=?", (hosp_id,))
    db.commit()
    audit("hospital_delete", "hospital", hosp_id, f"{hosp['name']} deleted")
    flash(f"{hosp['name']} deleted.", "ok")
    return redirect(url_for("hospitals"))


# ---------------------------------------------------------------- staff
@app.route("/staff")
@roles_required("super_admin", "admin", "dispatcher")
def staff_list():
    db = get_db()
    q = clean(request.args.get("q", ""), 100)
    role = request.args.get("role", "")
    status = request.args.get("status", "")
    sort = request.args.get("sort", "name")
    direction = "DESC" if request.args.get("dir", "desc") == "desc" else "ASC"
    allowed = {"name": "s.name", "role": "s.role", "status": "s.status"}
    order_col = allowed.get(sort, "s.name")
    where, params = [], []
    if q:
        like = "%" + q + "%"
        where.append("(s.name LIKE ? OR s.license_no LIKE ? OR s.certification LIKE ?)")
        params += [like] * 3
    if role in STAFF_ROLES:
        where.append("s.role = ?")
        params.append(role)
    if status in ("on_duty", "off_duty", "on_leave"):
        where.append("s.status = ?")
        params.append(status)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    page = to_int(request.args.get("page"), 1) or 1
    rows, page, pages, total = paginate(
        "SELECT s.*, a.unit_number AS amb_unit, u.email AS user_email FROM staff s"
        " LEFT JOIN ambulances a ON a.id=s.ambulance_id"
        " LEFT JOIN users u ON u.id=s.user_id" + where_sql,
        params, page, 10, f" ORDER BY {order_col} {direction}")
    return render_template("staff.html", rows=rows, page=page, pages=pages,
                           total=total, q=q, role=role, status=status,
                           sort=sort, direction=direction.lower())


@app.route("/staff/new", methods=["GET", "POST"])
@roles_required("super_admin", "admin")
def staff_new():
    db = get_db()
    ambulances = db.execute("SELECT * FROM ambulances ORDER BY unit_number").fetchall()
    users = db.execute(
        "SELECT * FROM users WHERE role IN ('paramedic','driver') AND id NOT IN"
        " (SELECT user_id FROM staff WHERE user_id IS NOT NULL) ORDER BY name").fetchall()
    if request.method == "POST":
        name = clean(request.form.get("name"), 100)
        role = request.form.get("role", "")
        phone = clean(request.form.get("phone"), 20)
        lic = clean(request.form.get("license_no"), 50)
        cert = clean(request.form.get("certification"), 200)
        amb_id = to_int(request.form.get("ambulance_id"))
        user_id = to_int(request.form.get("user_id"))
        status = request.form.get("status", "on_duty")
        if not name or role not in STAFF_ROLES or status not in ("on_duty", "off_duty", "on_leave"):
            return render_template("staff_form.html", error="Name, role and status are required.",
                                   member=None, form=request.form,
                                   ambulances=ambulances, users=users)
        cur = db.execute(
            "INSERT INTO staff (name, role, user_id, phone, license_no, certification,"
            " ambulance_id, status) VALUES (?,?,?,?,?,?,?,?)",
            (name, role, user_id, phone, lic, cert, amb_id, status))
        db.commit()
        audit("staff_create", "staff", cur.lastrowid, f"{name} ({role}) added")
        flash(f"{name} added to crews.", "ok")
        return redirect(url_for("staff_list"))
    return render_template("staff_form.html", member=None, form={},
                           ambulances=ambulances, users=users)


@app.route("/staff/<int:staff_id>/edit", methods=["GET", "POST"])
@roles_required("super_admin", "admin")
def staff_edit(staff_id):
    db = get_db()
    member = db.execute("SELECT * FROM staff WHERE id=?", (staff_id,)).fetchone()
    if not member:
        abort(404)
    ambulances = db.execute("SELECT * FROM ambulances ORDER BY unit_number").fetchall()
    users = db.execute("SELECT * FROM users WHERE role IN ('paramedic','driver') ORDER BY name").fetchall()
    if request.method == "POST":
        name = clean(request.form.get("name"), 100)
        role = request.form.get("role", "")
        phone = clean(request.form.get("phone"), 20)
        lic = clean(request.form.get("license_no"), 50)
        cert = clean(request.form.get("certification"), 200)
        amb_id = to_int(request.form.get("ambulance_id"))
        user_id = to_int(request.form.get("user_id"))
        status = request.form.get("status", "on_duty")
        if not name or role not in STAFF_ROLES or status not in ("on_duty", "off_duty", "on_leave"):
            return render_template("staff_form.html", error="Name, role and status are required.",
                                   member=member, form=request.form,
                                   ambulances=ambulances, users=users)
        db.execute("UPDATE staff SET name=?, role=?, user_id=?, phone=?, license_no=?,"
                   " certification=?, ambulance_id=?, status=? WHERE id=?",
                   (name, role, user_id, phone, lic, cert, amb_id, status, staff_id))
        db.commit()
        audit("staff_edit", "staff", staff_id, f"{name} ({role}) updated")
        flash(f"{name} updated.", "ok")
        return redirect(url_for("staff_list"))
    return render_template("staff_form.html", member=member, form=member,
                           ambulances=ambulances, users=users)


@app.route("/staff/<int:staff_id>/delete", methods=["POST"])
@roles_required("super_admin", "admin")
def staff_delete(staff_id):
    db = get_db()
    member = db.execute("SELECT * FROM staff WHERE id=?", (staff_id,)).fetchone()
    if not member:
        abort(404)
    db.execute("DELETE FROM staff WHERE id=?", (staff_id,))
    db.commit()
    audit("staff_delete", "staff", staff_id, f"{member['name']} removed")
    flash(f"{member['name']} removed.", "ok")
    return redirect(url_for("staff_list"))


# ---------------------------------------------------------------- analytics
@app.route("/analytics")
@login_required
def analytics():
    db = get_db()
    stats = response_stats(db)
    by_status = db.execute(
        "SELECT status, COUNT(*) n FROM incidents GROUP BY status").fetchall()
    by_type = db.execute(
        "SELECT incident_type, COUNT(*) n FROM incidents GROUP BY incident_type ORDER BY n DESC").fetchall()
    by_hosp = db.execute(
        "SELECT h.name, COUNT(*) n FROM incidents i JOIN hospitals h ON h.id=i.hospital_id"
        " WHERE i.status='completed' GROUP BY h.id ORDER BY n DESC").fetchall()
    by_amb = db.execute(
        "SELECT a.unit_number, COUNT(*) n FROM incidents i JOIN ambulances a ON a.id=i.ambulance_id"
        " GROUP BY a.id ORDER BY n DESC").fetchall()
    by_area = db.execute(
        "SELECT area, COUNT(*) n FROM incidents WHERE area != '' GROUP BY area ORDER BY n DESC").fetchall()
    fleet_use = db.execute(
        "SELECT status, COUNT(*) n FROM ambulances GROUP BY status").fetchall()
    donut = svg_donut(
        [(STATUS_LABELS[r["status"]], r["n"],
          {"reported": "#f59e0b", "dispatched": "#3b82f6", "on_scene": "#8b5cf6",
           "en_route": "#0ea5e9", "completed": "#16a34a", "cancelled": "#64748b"}[r["status"]])
         for r in by_status], "Incidents by status")
    bars_type = svg_bars([r["incident_type"] for r in by_type], [r["n"] for r in by_type],
                         "Incidents by type", "#dc2626")
    bars_hosp = svg_bars([r["name"][:18] for r in by_hosp], [r["n"] for r in by_hosp],
                         "Completed transports by hospital", "#0f766e")
    bars_area = svg_bars([r["area"] for r in by_area], [r["n"] for r in by_area],
                         "Incidents by area", "#1e293b")
    resp_labels, resp_vals = [], []
    for prio in PRIORITIES:
        if stats[prio]["dispatch"] is not None:
            resp_labels.append(prio.capitalize())
            resp_vals.append(stats[prio]["dispatch"])
    bars_resp = svg_bars(resp_labels, resp_vals, "Avg dispatch time by priority (min)", "#dc2626")
    return render_template("analytics.html", stats=stats, by_status=by_status,
                           by_type=by_type, by_hosp=by_hosp, by_amb=by_amb,
                           by_area=by_area, fleet_use=fleet_use, donut=donut,
                           bars_type=bars_type, bars_hosp=bars_hosp,
                           bars_area=bars_area, bars_resp=bars_resp,
                           fmt_mins=fmt_mins)


# ---------------------------------------------------------------- reports
@app.route("/reports")
@login_required
def reports():
    db = get_db()
    total = db.execute("SELECT COUNT(*) n FROM incidents").fetchone()["n"]
    completed = db.execute("SELECT COUNT(*) n FROM incidents WHERE status='completed'").fetchone()["n"]
    stats = response_stats(db)
    return render_template("reports.html", total=total, completed=completed, stats=stats)


@app.route("/reports/incidents.csv")
@login_required
def report_csv():
    db = get_db()
    rows = db.execute(
        "SELECT i.ref, i.caller_name, i.caller_phone, i.location, i.incident_type,"
        " i.priority, i.status, a.unit_number, h.name AS hosp,"
        " i.reported_at, i.dispatched_at, i.on_scene_at, i.en_route_at, i.completed_at"
        " FROM incidents i LEFT JOIN ambulances a ON a.id=i.ambulance_id"
        " LEFT JOIN hospitals h ON h.id=i.hospital_id ORDER BY i.reported_at DESC").fetchall()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Ref", "Caller", "Phone", "Location", "Type", "Priority", "Status",
                "Ambulance", "Hospital", "Reported", "Dispatched", "On Scene",
                "En Route", "Completed", "Dispatch min", "Arrival min", "Total min"])
    for r in rows:
        w.writerow([r["ref"], r["caller_name"], r["caller_phone"], r["location"],
                    r["incident_type"], r["priority"], r["status"], r["unit_number"] or "",
                    r["hosp"] or "", r["reported_at"], r["dispatched_at"] or "",
                    r["on_scene_at"] or "", r["en_route_at"] or "", r["completed_at"] or "",
                    minutes_between(r["reported_at"], r["dispatched_at"]) or "",
                    minutes_between(r["dispatched_at"], r["on_scene_at"]) or "",
                    minutes_between(r["reported_at"], r["completed_at"]) or ""])
    audit("report_export", "report", None, "Incidents CSV exported")
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=incidents-report.csv"})


@app.route("/reports/incidents.pdf")
@login_required
def report_pdf():
    from fpdf import FPDF
    db = get_db()
    rows = db.execute(
        "SELECT i.ref, i.caller_name, i.location, i.incident_type, i.priority,"
        " i.status, a.unit_number, i.reported_at, i.dispatched_at, i.on_scene_at,"
        " i.completed_at FROM incidents i LEFT JOIN ambulances a ON a.id=i.ambulance_id"
        " ORDER BY i.reported_at DESC").fetchall()
    stats = response_stats(db)
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.set_text_color(220, 38, 38)
    pdf.cell(0, 10, "RapidResponse EMS", ln=True)
    pdf.set_font("Helvetica", "", 11)
    pdf.set_text_color(30, 41, 59)
    pdf.cell(0, 7, "Ambulance Dispatch & Emergency Response - Incident Report", ln=True)
    pdf.cell(0, 7, f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}  |  Total incidents: {len(rows)}", ln=True)
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Average response times (minutes)", ln=True)
    pdf.set_font("Helvetica", "", 10)
    for prio in PRIORITIES:
        s = stats[prio]
        pdf.cell(0, 6, f"{prio.capitalize()}: dispatch {s['dispatch'] if s['dispatch'] is not None else '-'}"
                      f"  |  arrival {s['arrival'] if s['arrival'] is not None else '-'}"
                      f"  |  total {s['total'] if s['total'] is not None else '-'}"
                      f"  (n={s['n']})", ln=True)
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Incidents", ln=True)
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_fill_color(220, 38, 38)
    pdf.set_text_color(255, 255, 255)
    heads = ["Ref", "Caller", "Type", "Priority", "Status", "Unit", "Reported"]
    widths = [26, 30, 30, 18, 24, 16, 36]
    for h, wd in zip(heads, widths):
        pdf.cell(wd, 7, h, border=1, fill=True)
    pdf.ln()
    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(30, 41, 59)
    for r in rows:
        vals = [r["ref"], (r["caller_name"] or "")[:16], (r["incident_type"] or "")[:16],
                r["priority"], r["status"], r["unit_number"] or "-",
                (r["reported_at"] or "")[:16]]
        for v, wd in zip(vals, widths):
            pdf.cell(wd, 6, str(v), border=1)
        pdf.ln()
    audit("report_export", "report", None, "Incidents PDF exported")
    return Response(bytes(pdf.output()), mimetype="application/pdf",
                    headers={"Content-Disposition": "attachment; filename=incidents-report.pdf"})


# ---------------------------------------------------------------- search
@app.route("/search")
@login_required
def global_search():
    db = get_db()
    q = clean(request.args.get("q", ""), 100)
    results = {"incidents": [], "ambulances": [], "hospitals": [], "staff": []}
    if q:
        like = "%" + q + "%"
        results["incidents"] = db.execute(
            "SELECT i.*, a.unit_number AS amb_unit FROM incidents i"
            " LEFT JOIN ambulances a ON a.id=i.ambulance_id"
            " WHERE i.ref LIKE ? OR i.caller_name LIKE ? OR i.location LIKE ?"
            " OR i.incident_type LIKE ? OR i.area LIKE ? ORDER BY i.reported_at DESC LIMIT 10",
            (like, like, like, like, like)).fetchall()
        results["ambulances"] = db.execute(
            "SELECT * FROM ambulances WHERE unit_number LIKE ? OR make_model LIKE ?"
            " OR plate_number LIKE ? LIMIT 10", (like, like, like)).fetchall()
        results["hospitals"] = db.execute(
            "SELECT * FROM hospitals WHERE name LIKE ? OR address LIKE ?"
            " OR specialties LIKE ? LIMIT 10", (like, like, like)).fetchall()
        results["staff"] = db.execute(
            "SELECT s.*, a.unit_number AS amb_unit FROM staff s"
            " LEFT JOIN ambulances a ON a.id=s.ambulance_id"
            " WHERE s.name LIKE ? OR s.license_no LIKE ? LIMIT 10", (like, like)).fetchall()
    return render_template("search.html", q=q, results=results)


# ---------------------------------------------------------------- notifications
@app.route("/notifications")
@login_required
def notifications():
    db = get_db()
    me = current_user()
    page = to_int(request.args.get("page"), 1) or 1
    rows, page, pages, total = paginate(
        "SELECT * FROM notifications WHERE user_id=?", (me["id"],), page, 15,
        " ORDER BY created_at DESC, id DESC")
    return render_template("notifications.html", rows=rows, page=page,
                           pages=pages, total=total)


@app.route("/notifications/read/<int:notif_id>", methods=["POST"])
@login_required
def notif_read(notif_id):
    db = get_db()
    me = current_user()
    db.execute("UPDATE notifications SET is_read=1 WHERE id=? AND user_id=?",
               (notif_id, me["id"]))
    db.commit()
    return redirect(url_for("notifications"))


@app.route("/notifications/read-all", methods=["POST"])
@login_required
def notif_read_all():
    db = get_db()
    me = current_user()
    db.execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (me["id"],))
    db.commit()
    flash("All notifications marked as read.", "ok")
    return redirect(url_for("notifications"))


# ---------------------------------------------------------------- audit log
@app.route("/audit-log")
@roles_required("super_admin", "admin")
def audit_log():
    db = get_db()
    q = clean(request.args.get("q", ""), 100)
    where, params = [], []
    if q:
        like = "%" + q + "%"
        where.append("(action LIKE ? OR entity LIKE ? OR user_email LIKE ? OR detail LIKE ?)")
        params += [like] * 4
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    page = to_int(request.args.get("page"), 1) or 1
    rows, page, pages, total = paginate(
        "SELECT * FROM audit_log" + where_sql, params, page, 15,
        " ORDER BY created_at DESC, id DESC")
    return render_template("audit.html", rows=rows, page=page, pages=pages,
                           total=total, q=q)


# ---------------------------------------------------------------- settings / profile / users
@app.route("/settings", methods=["GET", "POST"])
@roles_required("super_admin", "admin")
def settings():
    db = get_db()
    me = current_user()
    keys = ["service_name", "emergency_number", "city", "response_target_min",
            "dispatch_auto_notify"]
    if request.method == "POST":
        for k in keys:
            v = clean(request.form.get(k), 100)
            if k == "response_target_min":
                if to_int(v) is None or to_int(v) < 1:
                    flash("Response target must be a positive number of minutes.", "error")
                    return redirect(url_for("settings"))
            if k == "dispatch_auto_notify":
                v = "1" if request.form.get(k) else "0"
            db.execute("INSERT INTO settings (key, value) VALUES (?,?)"
                       " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        db.commit()
        audit("settings_update", "settings", None, f"System settings updated by {me['email']}")
        flash("Settings saved.", "ok")
        return redirect(url_for("settings"))
    vals = {k: get_setting(k, "") for k in keys}
    return render_template("settings.html", vals=vals)


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    me = current_user()
    if request.method == "POST":
        name = clean(request.form.get("name"), 100)
        phone = clean(request.form.get("phone"), 20)
        new_pw = request.form.get("new_password", "")
        cur_pw = request.form.get("current_password", "")
        if not name:
            return render_template("profile.html", error="Name is required.", me=me)
        if phone and not PHONE_RE.match(phone):
            return render_template("profile.html", error="Enter a valid phone number.", me=me)
        db.execute("UPDATE users SET name=?, phone=? WHERE id=?", (name, phone, me["id"]))
        if new_pw:
            if not check_password_hash(me["password_hash"], cur_pw):
                return render_template("profile.html",
                                       error="Current password is wrong.", me=me)
            if len(new_pw) < 8:
                return render_template("profile.html",
                                       error="New password must be at least 8 characters.", me=me)
            db.execute("UPDATE users SET password_hash=? WHERE id=?",
                       (generate_password_hash(new_pw), me["id"]))
        db.commit()
        audit("profile_update", "user", me["id"], f"{me['email']} updated profile")
        flash("Profile saved.", "ok")
        return redirect(url_for("profile"))
    return render_template("profile.html", me=me)


@app.route("/admin/users")
@roles_required("super_admin", "admin")
def admin_users():
    db = get_db()
    page = to_int(request.args.get("page"), 1) or 1
    rows, page, pages, total = paginate(
        "SELECT u.*, h.name AS hosp_name FROM users u"
        " LEFT JOIN hospitals h ON h.id=u.hospital_id", (), page, 15,
        " ORDER BY u.id")
    return render_template("users.html", rows=rows, page=page, pages=pages, total=total)


@app.route("/admin/users/new", methods=["GET", "POST"])
@roles_required("super_admin")
def admin_user_new():
    db = get_db()
    hospitals = db.execute("SELECT * FROM hospitals ORDER BY name").fetchall()
    if request.method == "POST":
        name = clean(request.form.get("name"), 100)
        email = clean(request.form.get("email"), 120).lower()
        role = request.form.get("role", "")
        phone = clean(request.form.get("phone"), 20)
        hosp_id = to_int(request.form.get("hospital_id"))
        pw = request.form.get("password", "")
        error = None
        if not name or not email or not pw:
            error = "Name, email and password are required."
        elif not EMAIL_RE.match(email):
            error = "Enter a valid email address."
        elif role not in ROLES:
            error = "Choose a valid role."
        elif len(pw) < 8:
            error = "Password must be at least 8 characters."
        elif db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone():
            error = "That email is already registered."
        if error:
            return render_template("user_form.html", error=error, form=request.form,
                                   hospitals=hospitals)
        cur = db.execute(
            "INSERT INTO users (name, email, password_hash, role, phone, hospital_id)"
            " VALUES (?,?,?,?,?,?)",
            (name, email, generate_password_hash(pw), role, phone, hosp_id))
        db.commit()
        audit("user_create", "user", cur.lastrowid, f"{email} created as {role}")
        flash(f"User {name} created.", "ok")
        return redirect(url_for("admin_users"))
    return render_template("user_form.html", form={}, hospitals=hospitals)


@app.route("/admin/users/<int:user_id>/role", methods=["POST"])
@roles_required("super_admin")
def admin_user_role(user_id):
    db = get_db()
    me = current_user()
    target = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not target:
        abort(404)
    if target["id"] == me["id"]:
        flash("You cannot change your own role.", "error")
        return redirect(url_for("admin_users"))
    role = request.form.get("role", "")
    if role not in ROLES:
        flash("Invalid role.", "error")
        return redirect(url_for("admin_users"))
    db.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
    db.commit()
    audit("user_role", "user", user_id, f"{target['email']} role → {role}")
    flash(f"{target['name']} is now {ROLE_LABELS[role]}.", "ok")
    return redirect(url_for("admin_users"))


@app.route("/admin/users/<int:user_id>/toggle", methods=["POST"])
@roles_required("super_admin")
def admin_user_toggle(user_id):
    db = get_db()
    me = current_user()
    target = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not target:
        abort(404)
    if target["id"] == me["id"]:
        flash("You cannot disable your own account.", "error")
        return redirect(url_for("admin_users"))
    new = 0 if target["is_active"] else 1
    db.execute("UPDATE users SET is_active=? WHERE id=?", (new, user_id))
    db.commit()
    audit("user_toggle", "user", user_id,
          f"{target['email']} {'disabled' if new == 0 else 'enabled'}")
    flash(f"{target['name']} {'disabled' if new == 0 else 'enabled'}.", "ok")
    return redirect(url_for("admin_users"))


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5001)), debug=False)
