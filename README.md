# RapidResponse EMS — Ambulance Dispatch & Emergency Response System

Replaces **Skill Swap on port 5001** (for Hammad). A production-style
dispatch console: emergency incidents, ambulance fleet, hospitals and
receiving capacity, paramedic/driver crews, full dispatch workflow with
timestamps, response-time analytics, PDF/CSV reports, notifications,
audit log and six backend-enforced roles.

**Stack:** Python Flask + SQLite (plain `sqlite3`, no ORM) + Jinja
templates + vanilla CSS. No frontend framework, no external APIs,
no decorative AI features. Charts are server-rendered SVG from live
database data.

## Project layout

```
ambulance-dispatch/
  app.py            # the whole backend: routes, dispatch workflow, auth, reports
  schema.sql        # database tables (real foreign keys, indexes)
  seed.py           # demo users, hospitals, ambulances, staff, incidents
  ambulance.db      # created by seed.py
  AUDIT.md          # audit of the Skill Swap app this replaces
  QA-CHECKLIST.md   # what was tested, what was fixed
  templates/        # base, index, login, dashboard, incidents, incident,
                    # incident_form, fleet, fleet_form, fleet_detail,
                    # hospitals, hospital_form, hospital_detail, staff,
                    # staff_form, analytics, reports, search, notifications,
                    # audit, settings, profile, users, user_form, error
  static/style.css  # command-centre design system (red / white / dark slate)
  uploads/          # incident attachments (JPG/PNG/WebP/PDF, max 5 MB)
  venv/             # local virtual environment (not uploaded to EC2)
```

## How to run on your own laptop

```bash
cd ambulance-dispatch
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install flask fpdf2
python3 seed.py                 # creates ambulance.db with demo data
python3 app.py
```

Open http://localhost:5001

Demo accounts: `seed.py` creates one account per role — Super Admin, Admin,
Dispatcher, Paramedic, Driver, Hospital Coordinator.
Credentials are not published here.

Every role has its own dashboard view. Permissions are enforced in the
backend on every route — a Paramedic or Driver can only see and advance
incidents assigned to their own ambulance, and a Hospital Coordinator
can only see their own hospital and update its bed capacity. Trying a
forbidden URL directly returns 403.

Seeded data: 4 hospitals, 6 ambulances (AMB-101…AMB-106), 8 crew
members, 12 incidents across every workflow status, with realistic
timestamps so response-time averages are real numbers.

## Features

- **Incidents** — report with caller name/phone, location, area, type,
  priority, patients; global search, filter by status/priority/type,
  sort + pagination; edit (dispatcher/admin, not when closed).
- **Dispatch workflow** — reported → dispatched → on scene → en route
  to hospital → completed (or cancelled), with a timestamp at every
  step, a timeline on the incident page, and the ambulance freed and
  a hospital bed decremented on completion.
- **Fleet** — ambulances with type (BLS/ALS/ICU/Neonatal/Bike),
  status (available / on call / maintenance / out of service), base
  station, odometer, last service; status changes blocked while a
  unit is on an active incident.
- **Hospitals** — total / available / ICU beds, ER status
  (open / busy / divert / closed), specialties, incoming patients,
  recent handovers; coordinators update their own hospital's capacity.
- **Crews & staff** — paramedics, drivers, EMTs, doctors; licence,
  certification, assigned unit, linked login account.
- **Analytics** — average dispatch / arrival / total response times
  by priority, incidents by status/type/area/hospital/unit, fleet
  utilisation — all from live DB data, rendered as SVG charts.
- **Reports** — downloadable PDF incident report (fpdf2) and CSV
  export with per-incident response times.
- **Notifications** — in-app centre (dispatch alerts, assignments,
  incoming patients) with unread counts and mark-read.
- **Activity feed** — recent audit entries on the dashboard.
- **Audit log** — every login, creation, status change, dispatch,
  upload, settings and role change, with a searchable viewer.
- **Global search** — incidents, ambulances, hospitals, staff.
- **File uploads** — incident attachments, whitelist
  (JPG/PNG/WebP/PDF), 5 MB limit, safe filenames, staff-only access.
- **Profile & settings** — name/phone, password change (min 8 chars,
  current password required); system settings (service name,
  emergency number, city, response target, auto-notify).
- **User management** — Super Admin creates users, changes roles,
  enables/disables accounts (never their own).
- **Design** — sidebar command-centre layout, emergency red / white /
  dark slate, Inter with system fallbacks, working dark/light toggle,
  responsive (desktop/tablet/mobile), loading/empty states everywhere.

## Security

- Passwords hashed with `werkzeug.security`.
- Per-session CSRF token validated on **every** POST (`before_request`).
- Role decorators (`roles_required`) on every route; 403 on denial.
- `PRAGMA foreign_keys = ON` on every connection; FKs on all relations.
- Parameterised queries only — no SQL string interpolation.
- Input validation & length caps on every form; enum whitelists for
  statuses, priorities, types and roles; safe integer parsing.
- Sessions: 8-hour lifetime, HttpOnly + SameSite=Lax cookies.
- Secret key from `AMBULANCE_SECRET_KEY`, otherwise a generated key
  persisted to `.secret_key` (0600). No hardcoded production credentials.
- Uploads: extension whitelist, 5 MB limit, `secure_filename`,
  randomised stored names.

## Database (SQLite)

- `users` — id, name, email, password_hash, role, phone, hospital_id,
  is_active, created_at
- `hospitals` — id, name, address, phone, er_phone, total_beds,
  available_beds, icu_beds, er_status, specialties
- `ambulances` — id, unit_number, vehicle_type, make_model,
  plate_number, status, base_station, odometer_km, last_service, notes
- `staff` — id, name, role, user_id, phone, license_no, certification,
  ambulance_id, status
- `incidents` — id, ref, caller_name, caller_phone, location, area,
  incident_type, priority, status, description, patients, ambulance_id,
  hospital_id, reported_by, reported_at, dispatched_at, on_scene_at,
  en_route_at, completed_at, cancelled_reason
- `incident_timeline`, `incident_attachments`, `notifications`,
  `audit_log`, `settings`

## How to deploy on AWS EC2 (Ubuntu) — port 5001

1. **Security group:** in the instance's security group, add an
   inbound rule: Type **Custom TCP**, Port **5001**, Source **0.0.0.0/0**.
2. **Connect and install:**
   ```bash
   ssh -i your-key.pem ubuntu@<EC2-PUBLIC-IP>
   sudo apt update && sudo apt install -y python3 python3-venv python3-pip
   ```
3. **Copy the project** (from your laptop):
   ```bash
   scp -i your-key.pem -r ambulance-dispatch ubuntu@<EC2-PUBLIC-IP>:~/
   ```
   (Do not copy `venv/` or `ambulance.db` — rebuild/reseed on the server.)
4. **Run it on the server:**
   ```bash
   cd ~/ambulance-dispatch
   python3 -m venv venv && source venv/bin/activate
   pip install flask fpdf2 gunicorn
   python3 seed.py
   ```
   Run persistently (systemd service, matching the other class apps):
   ```bash
   sudo tee /etc/systemd/system/ambulance-dispatch.service > /dev/null <<'EOF'
   [Unit]
   Description=Ambulance Dispatch (port 5001)
   After=network.target
   [Service]
   User=ubuntu
   WorkingDirectory=/home/ubuntu/ambulance-dispatch
   ExecStart=/home/ubuntu/ambulance-dispatch/venv/bin/gunicorn -b 0.0.0.0:5001 app:app
   Restart=always
   [Install]
   WantedBy=multi-user.target
   EOF
   sudo systemctl daemon-reload
   sudo systemctl enable --now ambulance-dispatch
   ```
   Or for a quick demo: `PORT=5001 python3 app.py`.
5. **Share the public IP:** open `http://<EC2-PUBLIC-IP>:5001`.

## 2-minute class demo script

1. **(0:00) Landing page** — "This is RapidResponse EMS. Live counts:
   incidents handled, active now, units available, beds open."
2. **(0:15) Log in as Dispatcher** — "The dashboard shows active incidents by priority,
   fleet availability and real response-time averages."
3. **(0:35) Report an incident** — "Road Accident, critical, at Liberty
   Market. The clock starts." Then dispatch AMB-103 to it and pick
   City General Hospital.
4. **(1:00) Advance the workflow** — "On scene… en route… completed.
   Every step is timestamped, the unit frees up and a bed is used."
5. **(1:25) Analytics & reports** — "Average dispatch time by priority,
   incidents by type — all from the database. Download the PDF report."
6. **(1:45) Roles** — log in as Paramedic: "Sara only sees her own
   unit's incidents." Open `/audit-log` as Dispatcher: "403 — audit is
   admin-only." Log in as Super Admin to show it.
7. **(1:55) Close** — "Flask + SQLite + Jinja + plain CSS, one file of
   database, running on this EC2 public IP on port 5001."

## Run with Docker

```bash
cd ambulance-dispatch
# Build the offline wheelhouse first (the Dockerfile installs from it):
python3 -m pip wheel --no-cache-dir -w vendor -r requirements.txt
docker build -t ambulance-dispatch:latest .
docker run -d --name ambulance-dispatch -p 5001:5001 ambulance-dispatch:latest
```

**First start — seed the database (required).** The SQLite file
`ambulance.db` is NOT in the image (the live database file is committed to
the repository as a record, but the container starts empty) and the app does
NOT create its tables under gunicorn (`init_db()` in `app.py` only runs when started
with `python3 app.py`). So after the container starts, run the same
seed step the EC2 deploy uses:

```bash
docker exec ambulance-dispatch python3 seed.py
```

This builds `ambulance.db` from `schema.sql` plus the demo data (6
users, 4 hospitals, 6 ambulances, 8 crew, 12 incidents) with the demo
accounts created by `seed.py`. **Warning:** `seed.py` deletes
any existing `ambulance.db` first — never run it against a container
holding live data.

Then open http://localhost:5001

To keep data across container restarts, mount a volume for the DB
(and uploads) and seed once against it:

```bash
docker run -d --name ambulance-dispatch -p 5001:5001 \
  -v ambulance-data:/app \
  ambulance-dispatch:latest
docker exec ambulance-dispatch python3 seed.py   # first start only
```

Note: mounting the whole `/app` also shadows the copied code, so a
cleaner production setup is a named volume on a sub-path or a bind
mount of just the data files. There is no `docker-compose.yml` yet —
the two commands above are the whole setup; add one if the teacher
wants a single-command start.

## CI (Jenkins)

`Jenkinsfile` is a declarative pipeline (`agent any`) with these stages:

1. **Checkout** — clones the local repo
   `file:///home/hatch/workspace/projects/ambulance-dispatch`, branch
   `main`. (A Jenkins agent on another machine would need the repo on
   GitHub first — the `file://` URL only works on this host.)
2. **Test** — no `qa_test.py` exists for this app, so this stage runs
   `python3 -m py_compile app.py` plus `python3 -c "import app"` as a
   syntax/import check (after `pip install -r requirements.txt` so the
   import check is real). Output is saved to `test.log`.
3. **Docker Build** — `docker build -t ambulance-dispatch:latest .`
4. **Smoke Test** — starts the image detached on port 5001, runs the
   manual `docker exec <container> python3 seed.py` step (same reason
   as above — the landing page queries the DB, an unseeded container
   answers 500), retries `curl` for up to 30 s, then
   `curl -f http://localhost:5001/` expecting HTTP 200.
5. **Archive** — archives `test.log` and the fetched `smoke.html`.

`post: always` runs `docker rm -f ambulance-smoke` so the smoke-test
container never survives a run, pass or fail.
