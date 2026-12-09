# QA CHECKLIST — Ambulance Dispatch & Emergency Response System

Verified locally on port 5001, 2026-12-07. Automated suite:
`/tmp/qa_amb.py` (urllib, cookie jars per role) — **164 checks, 164 passed,
0 failed** on the final run against a freshly seeded database.
Server log after the run: **0 tracebacks**. App left in pristine seeded
state (re-seeded after QA); local QA server stopped afterwards.

## How it was tested
- Fresh `python3 seed.py`, server started with `PORT=5001 venv/bin/python app.py`.
- `curl`: home 200 + correct title, login page title, anonymous
  `/dashboard` redirects to login, static CSS 200.
- Automated script logged in as **all six roles** and exercised every
  route, every form, every workflow end-to-end (see below).
- Final smoke test after re-seed: all six demo accounts reach the
  dashboard with "Command dashboard" rendered.

## What passed (164 checks)
- **Public/anonymous**: home 200 with live counts, login page,
  anon dashboard/audit-log redirect to login, wrong password
  rejected, login without CSRF token → 403.
- **Per-role page sweep** (15 pages × 6 roles): dashboard, incidents,
  incident detail (1/7/10/12), fleet, fleet detail, hospitals, hospital
  detail, analytics, reports, search, notifications, profile — correct
  200 or 403 per role, including scoped access (paramedic/driver only
  see incidents of their own ambulance; hospital coordinator only their
  own hospital's incidents and hospital page).
- **Forbidden routes → 403**: dispatcher/paramedic/driver/hospital
  coordinator on `/audit-log`, `/settings`, `/admin/users`; paramedic on
  `/incident/new`, `/fleet/new`, `/hospital/new`, `/staff/new`;
  hospital coordinator viewing/editing another hospital → 403.
- **Admin-only pages work**: audit log (admin), users (super admin).
- **Incident workflow end to end**: create (dispatcher) → reported +
  timeline → invalid phone rejected → dispatch AMB-106 to City General
  → Dispatched → skip-to-completed rejected ("Cannot move…") → advance
  on_scene → en_route → completed, each with "is now …" flash →
  response times shown → unit freed (`pill available`) → hospital bed
  decremented. Separate incident cancelled with reason.
- **Role-scoped actions**: paramedic dispatch attempt → 403; paramedic
  advances their own unit's incident (INC-2026-0007) → En Route.
- **Uploads**: PDF attachment uploaded while incident active, listed
  and downloadable (200); `.exe` rejected ("Only JPG…"); upload form
  correctly absent on completed incidents.
- **Reports**: CSV export contains seeded refs + "Dispatch min";
  PDF export starts with `%PDF`; analytics renders `<svg>` charts from
  live data; global search finds AMB-101; incidents pagination page 2.
- **Security probes**: SQL-injection probe in search (`' OR 1=1--`)
  returns normal results, no error/leak; XSS probe
  (`<script>alert(1)</script>`) is escaped in output; POST without
  CSRF → 403.
- **CRUD**: add ambulance AMB-107; duplicate unit rejected; hospital
  coordinator updates own capacity (beds 40, ICU 17, ER open);
  coordinator editing another hospital → 403; add staff member; save
  settings; mark all notifications read; password change with wrong
  current password → error; super-admin role change; missing incident
  → 404; missing page → 404.

## Defects found and FIXED (not just reported)
1. **Seed FK failure** — `seed.py` set the coordinator's `hospital_id`
   before hospitals were inserted → `IntegrityError`. Fixed: moved the
   UPDATE after the hospital inserts.
2. **`paginate()` TypeError** — `params + [per_page, …]` crashed when
   `params` was a tuple (`/notifications`, `/admin/users` → 500).
   Fixed: `params = list(params)` at the top of `paginate()`.
3. **PDF crash** — fpdf2 Helvetica cannot encode the em-dash "—" in the
   report title (`FPDFUnicodeEncodingException` → 500). Fixed: replaced
   with "-".
4. **Cancelled incident crash risk** — incident template used
   `STATUS_FLOW.index(inc.status)`, which raises for `cancelled`.
   Fixed with an explicit order map.
5. **QA-script errors (not app bugs, fixed in the script)** — login
   POST without token; wrong scoped-access expectations for incident 1
   (AMB-101 crew / City General coordinator legitimately see it);
   dispatcher wrongly expected to be blocked from `/staff` (allowed by
   design); multipart CSRF token fetched from the POST-only upload URL;
   dispatch attempted to AMB-103 which the seed already has on_call
   (only AMB-106 is available after seeding); upload attempted after
   completion when the form is correctly hidden. Several checks were
   also tightened (they had passed spuriously on substring matches,
   e.g. "Dispatched" in the steps bar, "on_call" in a `<select>`).

## Not tested / known limits
- **Dark/light toggle and responsive layouts**: verified by code
  inspection (CSS `[data-theme="dark"]` variables, `localStorage`
  toggle in `base.html`, `@media (max-width:900px)` sidebar collapse)
  — not driven in a real browser (no live-browser access in this
  session). The coordinator should eyeball mobile width + the toggle.
- **EC2 deployment**: NOT deployed (per brief). Deploy steps are in
  `README.md` (systemd service, port 5001).
- **HTTPS**: session cookie `SECURE=False` (correct for plain-HTTP
  class demo; set True behind HTTPS).
- Demo data note: after seeding, only **AMB-106 is available** — the
  other four road units are on_call on seeded live incidents and
  AMB-105 is in maintenance. That is intentional seed realism, not a
  bug; the demo script dispatches AMB-106.
