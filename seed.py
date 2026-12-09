"""Seed the Ambulance Dispatch database with demo data.

Run:  python3 seed.py
It deletes the old ambulance.db first, so it is safe to re-run.

Demo logins:
  Super Admin          admin@ambulance.local      / admin123
  Admin                admin2@ambulance.local     / student123
  Dispatcher           dispatch@ambulance.local   / student123
  Paramedic            paramedic@ambulance.local  / student123
  Driver               driver@ambulance.local     / student123
  Hospital Coordinator hospital@ambulance.local  / student123
"""
import os
import sqlite3
from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "ambulance.db")


def ts(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def main():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    with open(os.path.join(BASE_DIR, "schema.sql")) as f:
        db.executescript(f.read())

    now = datetime.now()

    # ---------------------------------------------------------------- users
    users = [
        ("Super Admin", "admin@ambulance.local", "super_admin", "0300-1111111", "admin123"),
        ("Ayesha Admin", "admin2@ambulance.local", "admin", "0300-2222222", "student123"),
        ("Bilal Dispatcher", "dispatch@ambulance.local", "dispatcher", "0300-3333333", "student123"),
        ("Sara Paramedic", "paramedic@ambulance.local", "paramedic", "0300-4444444", "student123"),
        ("Usman Driver", "driver@ambulance.local", "driver", "0300-5555555", "student123"),
        ("Hira Coordinator", "hospital@ambulance.local", "hospital_coordinator", "0300-6666666", "student123"),
    ]
    uids = {}
    for name, email, role, phone, pw in users:
        cur = db.execute(
            "INSERT INTO users (name, email, password_hash, role, phone) VALUES (?,?,?,?,?)",
            (name, email, generate_password_hash(pw), role, phone))
        uids[email] = cur.lastrowid
    # -------------------------------------------------------------- hospitals
    hospitals = [
        ("City General Hospital", "Main Boulevard, Gulberg, Lahore", "042-35770001", "042-35770002",
         320, 42, 18, "open", "Trauma, Cardiology, Neurology, ICU"),
        ("Jinnah Memorial Hospital", "Ferozepur Road, Lahore", "042-99231111", "042-99231112",
         240, 15, 8, "busy", "Trauma, Orthopaedics, Burns"),
        ("Children's Care Hospital", "Johar Town, Lahore", "042-35210001", "042-35210002",
         150, 28, 6, "open", "Paediatrics, Neonatal ICU"),
        ("Riverside Cardiac Centre", "Canal Road, Lahore", "042-35880001", "042-35880002",
         120, 5, 4, "divert", "Cardiology, Cardiac Surgery, ICU"),
    ]
    hids = {}
    for h in hospitals:
        cur = db.execute(
            "INSERT INTO hospitals (name, address, phone, er_phone, total_beds, available_beds,"
            " icu_beds, er_status, specialties) VALUES (?,?,?,?,?,?,?,?,?)", h)
        hids[h[0]] = cur.lastrowid

    # Hospital coordinator is linked to City General Hospital (id 1).
    db.execute("UPDATE users SET hospital_id = 1 WHERE email = 'hospital@ambulance.local'")

    # ------------------------------------------------------------- ambulances
    ambulances = [
        ("AMB-101", "ALS", "Toyota Hiace — ALS", "LEA-101", "available", "Gulberg Station", 48200, "2026-11-15"),
        ("AMB-102", "ALS", "Toyota Hiace — ALS", "LEA-102", "on_call", "Ferozepur Station", 51100, "2026-11-02"),
        ("AMB-103", "BLS", "Suzuki Bolan — BLS", "LEA-103", "available", "Johar Town Station", 96400, "2026-10-20"),
        ("AMB-104", "ICU", "Mercedes Sprinter — Mobile ICU", "LEA-104", "available", "Gulberg Station", 23800, "2026-11-28"),
        ("AMB-105", "BLS", "Suzuki Bolan — BLS", "LEA-105", "maintenance", "Workshop", 120300, "2026-12-01"),
        ("AMB-106", "Neonatal", "Toyota Hiace — Neonatal", "LEA-106", "available", "Johar Town Station", 31200, "2026-11-10"),
    ]
    aids = {}
    for a in ambulances:
        cur = db.execute(
            "INSERT INTO ambulances (unit_number, vehicle_type, make_model, plate_number,"
            " status, base_station, odometer_km, last_service) VALUES (?,?,?,?,?,?,?,?)", a)
        aids[a[0]] = cur.lastrowid

    # ------------------------------------------------------------------ staff
    staff = [
        ("Sara Paramedic", "paramedic", uids["paramedic@ambulance.local"], "0300-4444444",
         "PM-2210", "ALS, PHTLS", aids["AMB-101"], "on_duty"),
        ("Danish Raza", "paramedic", None, "0300-7777777",
         "PM-1987", "ALS, ACLS", aids["AMB-102"], "on_duty"),
        ("Usman Driver", "driver", uids["driver@ambulance.local"], "0300-5555555",
         "DL-LHR-55210", "Defensive Driving, EVOC", aids["AMB-101"], "on_duty"),
        ("Zainab Tariq", "driver", None, "0300-8888888",
         "DL-LHR-61904", "Defensive Driving", aids["AMB-103"], "on_duty"),
        ("Hira Nawaz", "emt", None, "0300-9999999",
         "EMT-3341", "BLS, First Aid", aids["AMB-103"], "on_duty"),
        ("Ahmed Khan", "paramedic", None, "0300-1212121",
         "PM-2403", "ALS, Neonatal Resus.", aids["AMB-106"], "off_duty"),
        ("Fatima Noor", "doctor", None, "0300-3434343",
         "PMC-88120", "Emergency Medicine", aids["AMB-104"], "on_duty"),
        ("Bilal Ahmed", "driver", None, "0300-5656565",
         "DL-LHR-71022", "Defensive Driving", aids["AMB-104"], "on_leave"),
    ]
    for s in staff:
        db.execute(
            "INSERT INTO staff (name, role, user_id, phone, license_no, certification,"
            " ambulance_id, status) VALUES (?,?,?,?,?,?,?,?)", s)

    # --------------------------------------------------------------- incidents
    # (ref, caller, phone, location, area, type, priority, status, desc,
    #  patients, ambulance, hospital, reported_minutes_ago,
    #  dispatch_delay_min, scene_delay_min, enroute_delay_min, complete_delay_min)
    incidents = [
        ("INC-2026-0001", "Ahmed Raza", "0321-4001001", "MM Alam Road near Hussain Chowk",
         "Gulberg", "Road Accident", "critical", "completed",
         "Two-car collision, one patient with head injury, conscious.", 1,
         "AMB-101", "City General Hospital", 320, 4, 11, 9, 38),
        ("INC-2026-0002", "Fatima Bibi", "0333-2002002", "House 14, Street 7, Model Town",
         "Model Town", "Cardiac", "critical", "completed",
         "65-year-old male, chest pain and breathlessness, suspected MI.", 1,
         "AMB-104", "Riverside Cardiac Centre", 290, 3, 9, 12, 45),
        ("INC-2026-0003", "Usman Ali", "0301-5553003", "Ferozepur Road, Kalma Chowk underpass",
         "Gulberg", "Road Accident", "high", "completed",
         "Motorbike skid, rider with fractured leg and abrasions.", 1,
         "AMB-103", "Jinnah Memorial Hospital", 260, 6, 14, 10, 30),
        ("INC-2026-0004", "Ayesha Khan", "0345-6004004", "Liberty Market, parking lot",
         "Gulberg", "Trauma", "high", "completed",
         "Fall from height at construction site, back injury.", 1,
         "AMB-102", "City General Hospital", 200, 5, 12, 8, 35),
        ("INC-2026-0005", "Bilal Hussain", "0312-7005005", "Johar Town, Block C, near Expo Centre",
         "Johar Town", "Respiratory", "medium", "completed",
         "Asthma attack, patient on nebuliser at home, worsening.", 1,
         "AMB-103", "City General Hospital", 180, 8, 16, 11, 28),
        ("INC-2026-0006", "Nadia Shah", "0308-8006006", "DHA Phase 5, Sector A, House 88",
         "DHA", "Obstetric", "high", "en_route",
         "Woman in labour, 38 weeks, contractions 4 minutes apart.", 1,
         "AMB-102", "City General Hospital", 55, 4, 13, 6, None),
        ("INC-2026-0007", "Hassan Javed", "0322-9007007", "Canal Road, near Thokar Niaz Baig",
         "Thokar", "Road Accident", "critical", "on_scene",
         "Multi-vehicle pile-up, three patients, one trapped.", 3,
         "AMB-101", "Jinnah Memorial Hospital", 38, 3, 10, None, None),
        ("INC-2026-0008", "Maryam Iqbal", "0331-1008008", "Allama Iqbal Town, Moon Market",
         "Iqbal Town", "Stroke", "critical", "dispatched",
         "Elderly female, facial droop and slurred speech, onset 20 min ago.", 1,
         "AMB-104", "City General Hospital", 22, 5, None, None, None),
        ("INC-2026-0009", "Kashif Mehmood", "0344-2009009", "Wapda Town, Roundabout",
         "Wapda Town", "Fire / Burns", "high", "dispatched",
         "Kitchen fire, one patient with burns to forearm.", 1,
         "AMB-103", "Jinnah Memorial Hospital", 15, 2, None, None, None),
        ("INC-2026-0010", "Sana Tariq", "0309-3010010", "Askari 11, Sector B",
         "Askari", "Paediatric", "medium", "reported",
         "4-year-old with high fever and febrile seizure.", 1,
         None, None, 9, None, None, None, None),
        ("INC-2026-0011", "Imran Sheikh", "0323-4011011", "Railway Station, Platform 2",
         "Lahore Cantt", "Overdose", "high", "reported",
         "Young male found unconscious, suspected overdose.", 1,
         None, None, 4, None, None, None, None),
        ("INC-2026-0012", "Rabia Anwar", "0300-5012012", "Shadman Market, Main Road",
         "Shadman", "Other", "low", "cancelled",
         "Caller reported a fainting person; bystanders confirmed patient recovered and left.",
         1, None, None, 65, None, None, None, None),
    ]
    disp = uids["dispatch@ambulance.local"]
    for (ref, caller, phone, loc, area, itype, prio, status, desc, patients,
         amb, hosp, rep_ago, dd, sd, ed, cd) in incidents:
        reported = now - timedelta(minutes=rep_ago)
        dispatched = reported + timedelta(minutes=dd) if dd is not None else None
        on_scene = dispatched + timedelta(minutes=sd) if dispatched and sd is not None else None
        en_route = on_scene + timedelta(minutes=ed) if on_scene and ed is not None else None
        completed = en_route + timedelta(minutes=cd) if en_route and cd is not None else None
        cur = db.execute(
            "INSERT INTO incidents (ref, caller_name, caller_phone, location, area,"
            " incident_type, priority, status, description, patients, ambulance_id,"
            " hospital_id, reported_by, reported_at, dispatched_at, on_scene_at,"
            " en_route_at, completed_at, cancelled_reason)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ref, caller, phone, loc, area, itype, prio, status, desc, patients,
             aids.get(amb) if amb else None, hids.get(hosp) if hosp else None,
             disp, ts(reported),
             ts(dispatched) if dispatched else None,
             ts(on_scene) if on_scene else None,
             ts(en_route) if en_route else None,
             ts(completed) if completed else None,
             "Patient recovered on scene; no transport needed." if status == "cancelled" else ""))
        iid = cur.lastrowid
        # Timeline: one row per reached stage.
        stages = [("reported", "Emergency call received.", reported)]
        if dispatched:
            stages.append(("dispatched", f"Unit {amb} dispatched.", dispatched))
        if on_scene:
            stages.append(("on_scene", f"Crew on scene — {amb}.", on_scene))
        if en_route:
            stages.append(("en_route", f"En route to {hosp}.", en_route))
        if completed:
            stages.append(("completed", f"Patient handed over at {hosp}.", completed))
        if status == "cancelled":
            stages.append(("cancelled", "Incident cancelled — patient recovered.", reported + timedelta(minutes=6)))
        for st, note, when in stages:
            db.execute(
                "INSERT INTO incident_timeline (incident_id, status, note, actor_id, actor_name, created_at)"
                " VALUES (?,?,?,?,?,?)",
                (iid, st, note, disp, "Bilal Dispatcher", ts(when)))
        # Keep fleet status consistent with live incidents.
        if status in ("dispatched", "on_scene", "en_route") and amb:
            db.execute("UPDATE ambulances SET status='on_call' WHERE unit_number=?", (amb,))

    # ------------------------------------------------------------ notifications
    notes = [
        (uids["dispatch@ambulance.local"], "dispatcher", "New critical incident",
         "INC-2026-0007: Road Accident reported at Canal Road — 3 patients.", "/incident/7"),
        (uids["paramedic@ambulance.local"], "paramedic", "Dispatch assigned",
         "You are assigned to INC-2026-0007 on AMB-101.", "/incident/7"),
        (uids["driver@ambulance.local"], "driver", "Dispatch assigned",
         "Drive AMB-101 to INC-2026-0007, Canal Road.", "/incident/7"),
        (uids["hospital@ambulance.local"], "hospital_coordinator", "Incoming patient",
         "INC-2026-0006 en route to City General Hospital.", "/incident/6"),
        (uids["admin@ambulance.local"], "super_admin", "Fleet alert",
         "AMB-105 is in maintenance — 5 units available.", "/fleet"),
    ]
    for n in notes:
        db.execute(
            "INSERT INTO notifications (user_id, role, title, message, link) VALUES (?,?,?,?,?)", n)

    # ------------------------------------------------------------ audit + settings
    db.execute(
        "INSERT INTO audit_log (user_id, user_email, action, entity, entity_id, detail)"
        " VALUES (?,?,?,?,?,?)",
        (disp, "dispatch@ambulance.local", "seed", "system", None,
         "Demo data seeded: 6 users, 4 hospitals, 6 ambulances, 8 staff, 12 incidents."))
    settings = [
        ("service_name", "RapidResponse EMS"),
        ("emergency_number", "1122"),
        ("city", "Lahore"),
        ("response_target_min", "8"),
        ("max_upload_mb", "5"),
        ("dispatch_auto_notify", "1"),
    ]
    for k, v in settings:
        db.execute("INSERT INTO settings (key, value) VALUES (?,?)", (k, v))

    db.commit()
    db.close()
    print("Seeded 6 users, 4 hospitals, 6 ambulances, 8 staff, 12 incidents.")
    print("Super Admin: admin@ambulance.local / admin123")
    print("Other roles: dispatch@ / paramedic@ / driver@ / hospital@ / admin2@ambulance.local / student123")


if __name__ == "__main__":
    main()
