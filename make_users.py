"""Run once: python make_users.py
Creates the first ADMIN account (the owner). Tenant accounts are created
by the admin inside the app (Tenants > Add Tenant).
WARNING: this overwrites data/users.json."""
import json
import os
from werkzeug.security import generate_password_hash

users = [
    {"user_id": "u1", "username": "admin",
     "password_hash": generate_password_hash("admin123"),
     "role": "admin", "tenant_id": None},
]

os.makedirs("data", exist_ok=True)
with open("data/users.json", "w") as f:
    json.dump(users, f, indent=4)

print("users.json created.  Login: admin / admin123")