# AUDIT — Skill Swap app (the app this system replaces on port 5001)

Audited: 2026-12-07. Source: `~/workspace/projects/skill-swap/` —
`app.py` (417 lines), `schema.sql` (52 lines), `seed.py` (133 lines),
13 Jinja templates, 128-line plain CSS. Stack: Flask + SQLite
(plain `sqlite3`, no ORM) + Jinja + vanilla CSS. The new
Ambulance Dispatch & Emergency Response System keeps the same stack and
house structure (`app.py`, `schema.sql`, `seed.py`, `templates/`,
`static/style.css`, `README.md`) and fixes every weakness below.

## What is already good (kept)

- Passwords **are hashed** with werkzeug `generate_password_hash` /
  `check_password_hash` — no plaintext passwords anywhere.
- All SQL uses **parameterised queries** (`?` placeholders); no string
  interpolation into SQL, so no SQL-injection hole in the existing code.
- Jinja auto-escaping is on by default, so rendered user content is
  escaped (no raw `|safe` on user input in the templates).
- Sessions are server-side signed cookies holding only `user_id`.
- Admin check exists on `/admin` (`me["is_admin"]`).

## Security weaknesses found (all fixed in the new app)

1. **No CSRF protection anywhere.** Every state-changing route is a
   bare POST (`/booking/<id>/complete`, `/booking/<id>/cancel`,
   `/admin/delete/...`, `/profile`, `/register`, `/login`) with no
   token. Any site the user visits while logged in could forge those
   requests. → New app: per-session CSRF token, validated in
   `before_request` on every POST, token in every form.
2. **Hardcoded secret key.** `app.secret_key =
   "skill-swap-dev-key-change-me"` in source. Anyone with the repo can
   forge sessions. → New app: secret from `AMBULANCE_SECRET_KEY` env
   var, otherwise a generated key persisted to `.secret_key` (0600),
   never committed with a known value.
3. **Foreign keys declared but never enforced, and no `PRAGMA
   foreign_keys = ON`.** `schema.sql` declares `FOREIGN KEY`
   clauses, but `get_db()` never enables enforcement, so SQLite
   silently allows orphan rows (e.g. a booking pointing at a deleted
   user). → New app: `PRAGMA foreign_keys = ON` on every connection
   plus real FKs on every relation, with `ON DELETE` rules.
4. **Backend permission enforcement is thin and inconsistent.**
   `/admin` checks `is_admin`, but `/booking/<id>/complete` and
   `/cancel` only check the user is a participant — there is no role
   system at all (single boolean `is_admin`), no 403 responses
   (failed checks silently redirect), and no per-route decorator.
   → New app: six roles (Super Admin, Admin, Dispatcher, Paramedic,
   Driver, Hospital Coordinator), a `roles_required()` decorator on
   every route, 403 page on denial, and role checks re-verified
   server-side on every action (e.g. a paramedic may only advance
   incidents assigned to their crew).
5. **Sessions unhardened.** No `PERMANENT_SESSION_LIFETIME`, no
   `SESSION_COOKIE_HTTPONLY` / `SAMESITE` flags. → New app: 8-hour
   lifetime, HttpOnly + SameSite=Lax cookies.
6. **No audit logging.** Nothing records who changed what — no
   `audit_log` table, no login/change history. → New app: `audit_log`
   table written on every mutation + a viewer page for admins.
7. **No input validation beyond emptiness.** Names/emails are only
   `.strip()`-ed; no length caps, no email-format check, no phone
   validation, no enum validation on `time_slot` beyond membership.
   Ratings do `int(request.form["stars"])` with no `try/except` — a
   non-numeric value crashes with a 500. → New app: `clean()` length
   caps, enum whitelists for every status/priority/type, `to_int`
   safe parsing, phone/email format checks.
8. **No file-upload handling** (nothing to attack yet, but also no
   safe-upload pattern to copy). → New app: whitelist
   (`jpg/jpeg/png/webp/pdf`), 5 MB limit, `secure_filename`, uploads
   served only to logged-in staff.
9. **No notification / activity system, no global search, no
   pagination or sorting** — listings are unbounded `SELECT ... ORDER
   BY id DESC` dumps. → New app: notification centre, activity feed
   (from audit log), global search, sort + pagination on every table.
10. **Design:** 128-line plain CSS, system-ui font, top nav only,
    no dark mode, no charts, no responsive sidebar. → New app: full
    enterprise redesign — sidebar command-centre layout, emergency
    red / white / dark slate identity, Inter + system fallbacks,
    dark/light toggle, server-rendered SVG charts from live DB data.

## Data / behaviour preserved in spirit (not in data)

- Same run model: `python3 seed.py` then `python3 app.py`
  (or `gunicorn -b 0.0.0.0:5001 app:app` on EC2, port **5001**).
- Same demo-account convention: seeded users, one account per role
  (credentials are not published).
- No Skill Swap data is migrated: the dispatch system is a clean
  replacement for Hammad's slot; the old `skillswap.db` is untouched.
