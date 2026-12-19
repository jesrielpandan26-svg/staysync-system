"""Reset StaySync to clean DEMO data.

Run from anywhere:   python seed_demo.py
WARNING: this overwrites everything in the data folder.

Logins after running:
    admin  / admin123     (owner)
    maria  / maria123     (Student tenant,  room 101)
    juan   / juan123      (Regular tenant,  room 102)
    ana    / ana123       (Bedspace tenant, room 103, bed 2)
    pedro  / pedro123     (ARCHIVED tenant: login is blocked until restored)

maria and juan already have a profile (no photo yet). ana has NO profile,
so logging in as ana shows the first-time "Set up your profile" page.
"""
import os
import shutil
from datetime import date, timedelta
from werkzeug.security import generate_password_hash
from core.storage import JsonStorage

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
# archive dates are relative to today, so the demo items never expire before a presentation
ARCHIVED_3_DAYS_AGO = (date.today() - timedelta(days=3)).isoformat()
ARCHIVED_1_DAY_AGO = (date.today() - timedelta(days=1)).isoformat()


def put(name, records):
    """Save a list of records into one file in the data folder."""
    JsonStorage(os.path.join(DATA, name)).save(records)


put("users.json", [
    {"user_id": "u1", "username": "admin", "password_hash": generate_password_hash("admin123"), "role": "admin", "tenant_id": None},
    {"user_id": "u2", "username": "maria", "password_hash": generate_password_hash("maria123"), "role": "tenant", "tenant_id": "t1"},
    {"user_id": "u3", "username": "juan",  "password_hash": generate_password_hash("juan123"),  "role": "tenant", "tenant_id": "t2"},
    {"user_id": "u4", "username": "ana",   "password_hash": generate_password_hash("ana123"),   "role": "tenant", "tenant_id": "t3"},
    {"user_id": "u5", "username": "pedro", "password_hash": generate_password_hash("pedro123"), "role": "tenant", "tenant_id": "t4"},
])

put("rooms.json", [
    {"room_number": "101", "capacity": 2, "monthly_rate": 4000.0},
    {"room_number": "102", "capacity": 3, "monthly_rate": 4500.0},
    {"room_number": "103", "capacity": 4, "monthly_rate": 6000.0},
    {"room_number": "104", "capacity": 2, "monthly_rate": 5000.0},
])

put("tenants.json", [
    {"tenant_id": "t1", "name": "Maria Santos", "contact_number": "09171234567", "room_number": "101",
     "move_in_date": "2026-09-01", "payment_status": "Paid", "tenant_type": "StudentTenant",
     "school": "University of Mindanao", "discount_rate": 0.1},
    {"tenant_id": "t2", "name": "Juan Dela Cruz", "contact_number": "09181234567", "room_number": "102",
     "move_in_date": "2026-10-05", "payment_status": "Unpaid", "tenant_type": "RegularTenant",
     "deposit": 4000.0},
    {"tenant_id": "t3", "name": "Ana Reyes", "contact_number": "09191234567", "room_number": "103",
     "move_in_date": "2026-11-01", "payment_status": "Unpaid", "tenant_type": "BedspaceTenant",
     "bed_number": 2},
    {"tenant_id": "t4", "name": "Pedro Garcia", "contact_number": "09201234567", "room_number": "104",
     "move_in_date": "2026-08-15", "payment_status": "Paid", "tenant_type": "RegularTenant",
     "deposit": 5000.0, "archived_on": ARCHIVED_3_DAYS_AGO},
])

put("requests.json", [
    {"request_id": "r1", "tenant_id": "t2", "category": "Plumbing", "description": "The kitchen sink is leaking.",
     "date_reported": "2026-11-25", "status": "Pending", "admin_note": ""},
    {"request_id": "r2", "tenant_id": "t1", "category": "Internet", "description": "Wi-Fi is very slow in the evening.",
     "date_reported": "2026-11-24", "status": "In Progress", "admin_note": "Technician coming Friday."},
    {"request_id": "r3", "tenant_id": "t3", "category": "Electrical", "description": "The ceiling light in room 103 flickers.",
     "date_reported": "2026-11-20", "status": "Resolved", "admin_note": "Bulb replaced.",
     "archived_on": ARCHIVED_1_DAY_AGO},
])

put("announcements.json", [
    {"announcement_id": "a1", "title": "Monthly rent due", "message": "Please pay your rent on or before the 5th of every month.",
     "date_posted": "2026-11-01"},
    {"announcement_id": "a2", "title": "House rules reminder", "message": "Quiet hours are from 10 PM to 6 AM. Thank you for your cooperation.",
     "date_posted": "2026-11-15"},
])

put("profiles.json", [
    {"tenant_id": "t1", "home_address": "Purok 3, Brgy. Talomo, Davao City", "emergency_name": "Rosa Santos (mother)",
     "emergency_number": "09171112222", "photo": None, "updated_on": "2026-09-01"},
    {"tenant_id": "t2", "home_address": "Poblacion, Digos City, Davao del Sur", "emergency_name": "Jose Dela Cruz (father)",
     "emergency_number": "09183334444", "photo": None, "updated_on": "2026-10-05"},
])

def month(back):
    """'YYYY-MM' for this month (back=0), last month (back=1), ..."""
    y, m = date.today().year, date.today().month - back
    while m < 1:
        y, m = y - 1, m + 12
    return f"{y}-{m:02d}"


def paid_day(back, day):
    """A date inside that month, never in the future."""
    y, m = (int(x) for x in month(back).split("-"))
    return min(date(y, m, day), date.today()).isoformat()


# rent history: Maria paid every month (bill 3600 with her 10% discount),
# Juan and Ana have not paid THIS month yet, so they show as Unpaid.
put("payments.json", [
    {"payment_id": "p1", "tenant_id": "t1", "month": month(2), "amount": 3600.0, "paid_on": paid_day(2, 3)},
    {"payment_id": "p2", "tenant_id": "t1", "month": month(1), "amount": 3600.0, "paid_on": paid_day(1, 4)},
    {"payment_id": "p3", "tenant_id": "t1", "month": month(0), "amount": 3600.0, "paid_on": paid_day(0, 2)},
    {"payment_id": "p4", "tenant_id": "t2", "month": month(2), "amount": 4500.0, "paid_on": paid_day(2, 5)},
    {"payment_id": "p5", "tenant_id": "t2", "month": month(1), "amount": 4500.0, "paid_on": paid_day(1, 7)},
    {"payment_id": "p6", "tenant_id": "t3", "month": month(1), "amount": 1500.0, "paid_on": paid_day(1, 5)},
])

# nobody has opened anything yet, so tenants see "new" badges in the sidebar
put("notifications.json", [])

# remove uploaded profile photos from earlier demos
shutil.rmtree(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "uploads", "profiles"),
              ignore_errors=True)

print("Demo data created.")
print("  admin / admin123   |   maria / maria123   |   juan / juan123   |   ana / ana123   |   pedro / pedro123 (archived)")
