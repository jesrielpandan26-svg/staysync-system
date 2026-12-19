# StaySync – Boarding House Management System

StaySync is a web app for a boarding house owner and their tenants, built with Python (Flask) using Object-Oriented Programming. The owner manages rooms, tenants, rent payments, maintenance requests and announcements. Each tenant logs in to see their own room, bill and requests.

**[Try the live demo](https://staysync-demo.onrender.com)** (no install; demo accounts are on the sign-in page)

![StaySync owner dashboard](docs/screenshots/admin-dashboard.png)

## Screenshots

| Room map | Tenant account |
|---|---|
| ![Room map with one bed icon per space](docs/screenshots/room-map.png) | ![Tenant view with room, rent status and request tracker](docs/screenshots/tenant-dashboard.png) |
| Every room as a tile, with a bed icon for each space | What a tenant sees: their room, this month's rent, request progress and rent history |

<p align="center"><img src="docs/screenshots/login.png" alt="Sign-in page with demo accounts" width="60%"><br><sub>Sign-in page: one login for owners and tenants; the live demo lists test accounts</sub></p>

## Features

**Owner (admin)**
- Dashboard: counts (tenants, rooms, free beds, unpaid, pending requests), **rent summary** (expected / collected / still unpaid, with progress bar), **occupancy** (beds taken, full / with space / empty rooms), the latest unpaid tenants with a **Mark paid** button, the latest pending requests, a reminder when tenants have not set up their profile, and quick actions
- **Room map**: every room is a tile with one bed icon per space (filled = taken). Click a room to see who lives there, their bill and payment status, delete an empty room, or **Add tenant here**
- Tenants: add (with a login account), list with **profile photos**, view a tenant's **profile** (photo, address, emergency contact), **live search** (filters while you type by ID, name, room or contact), edit, mark rent as paid, delete (moves to the Archive)
- Three tenant types with different billing: Regular, Student (discount), Bedspace. The Add/Edit form shows a **live bill preview** worked out by the real Python classes
- **Payment history**: Mark paid records the month, amount and date. At the start of a new month, tenants go back to Unpaid automatically
- Maintenance requests: view all, change status (Pending → In Progress → Resolved), add a note. **Resolved requests move to the Archive automatically.**
- Announcements: post and delete
- **Archive (recycle bin):** deleted tenants and resolved requests are kept for **30 days**, then deleted automatically. From the Archive you can restore a tenant (if their room still has space), reopen a request, or delete either one for good. An archived tenant's login is blocked, and their room space is freed.
- **Sidebar badges**: pending requests and unpaid tenants
- Every delete asks for confirmation

**Tenant**
- **First login: "Set up your profile"**: photo, home address and emergency contact. The other pages unlock after this, so the owner can recognise every tenant.
- My Profile: update the photo or details any time
- My Account: a **room key tag** with their room number, this month's rent (Paid / Not paid yet), open requests with a **progress tracker** (Pending → In Progress → Resolved), the latest announcements and their **rent history**
- **Sidebar badges** for new announcements and for requests the owner has updated since they last looked
- Submit a maintenance request and follow its status
- Read announcements

**Both:** one login page; every page checks the user's role. Messages pop up as **toasts** in the corner. A **Dark mode** switch in the sidebar is remembered per browser. The colors (navy, royal blue, teal) come from the logo.

## Live demo

Try it online (no install): **https://staysync-demo.onrender.com**

The sign-in page lists the demo accounts; click one to log in. The demo data resets whenever the app restarts. On the free plan the app sleeps when nobody uses it, so the first visit can take up to a minute to load.

## How to run

### Windows (easiest)
Double-click **`run.bat`**. The first time, it creates the virtual environment, installs Flask and creates the demo data. It then opens http://127.0.0.1:5000.

### Manual
```bash
python -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
python seed_demo.py            # creates the demo accounts and data
python app.py
```
Then open http://127.0.0.1:5000

The app works **without internet**: Bootstrap, icons and the font are bundled in `static/vendor`.

### Demo logins (after `python seed_demo.py`)

| Role | Username | Password | Details |
|---|---|---|---|
| Owner (admin) | `admin` | `admin123` | |
| Student tenant | `maria` | `maria123` | Room 101, 10% discount |
| Regular tenant | `juan` | `juan123` | Room 102 |
| Bedspace tenant | `ana` | `ana123` | Room 103, bed 2. Has **no profile yet**, so you see the first-time setup page |
| Archived tenant | `pedro` | `pedro123` | In the Archive, so login is blocked until restored |

**Reset the demo data before every presentation:** `python seed_demo.py` (this overwrites everything in `data/`).
To start with only an admin account and no data, run `python make_users.py` instead.

## Project structure

```
staysync/
├── app.py              Flask routes (the pages). Thin: calls the managers.
├── core/
│   ├── models.py       Classes: User, Archivable (mixin), Tenant (abstract) + 3 subclasses, Room, MaintenanceRequest, Announcement, Profile, Payment
│   ├── managers.py     Business rules: AuthManager, RoomManager, TenantManager, RequestManager, AnnouncementManager, ProfileManager, PaymentManager, NotificationManager
│   ├── storage.py      JsonStorage: safe load/save of one JSON file
│   └── exceptions.py   Custom exceptions (all inherit BoardingHouseError)
├── data/               JSON "database" files
├── templates/          HTML pages
├── static/             CSS, JS, logo, bundled libraries
├── docs/               UML class diagram and login flow
├── seed_demo.py        Resets the demo data
├── make_users.py       Creates only the admin account
└── run.bat             One-click start on Windows
```

## Where the OOP concepts are

| Concept | Where | What to look at |
|---|---|---|
| **Encapsulation** | `core/models.py` | All attributes are private (`_name`, `_status` …) and read through `@property`. Setters validate, e.g. `Tenant.name` rejects an empty name and `MaintenanceRequest.status` only accepts `Pending / In Progress / Resolved`. |
| **Composition / association** | `core/models.py`, `core/managers.py` | Each tenant has one `Profile` (linked by `tenant_id`). `ProfileManager` hides the photo-file handling: it checks the type and size, gives the file a safe name, and deletes the old photo. |
| **Abstraction** | `core/models.py`, `core/managers.py` | `Tenant(ABC)` has the abstract method `compute_monthly_bill`, so it cannot be created directly. The manager classes hide the business rules from the web pages: `app.py` never touches JSON. |
| **Inheritance** | `core/models.py`, `core/exceptions.py` | `RegularTenant`, `StudentTenant`, `BedspaceTenant` extend `Tenant` and call `super().__init__`. All custom exceptions extend `BoardingHouseError`. The **`Archivable` mixin** is inherited by both `Tenant` and `MaintenanceRequest` (multiple inheritance: `Tenant(Archivable, ABC)`), so the archive logic (`archive()`, `days_left()`, `is_expired()`) is written once. |
| **Polymorphism** | `TenantManager.monthly_bill()`, `/admin/api/bill-preview` in `app.py` | Calls `tenant.compute_monthly_bill(rate)` without checking the type. Regular pays the full rate, Student pays `rate × (1 − discount)`, Bedspace pays `rate ÷ 4`. The live bill preview builds a temporary tenant of the chosen type with `Tenant.from_dict()` and asks it for its bill. |

## Exception handling

- **Custom exceptions** in `core/exceptions.py`: `DuplicateTenantError`, `TenantNotFoundError`, `RoomFullError`, `InvalidInputError`, `AuthenticationError`, `PermissionDeniedError`, plus `StorageError` in `core/storage.py`.
- The routes in `app.py` catch `BoardingHouseError` and show the message instead of crashing. Bad input (letters in a number field, `nan`, blank fields) is rejected with a friendly message.
- **`try / except / else`**: `login()` in `app.py` and `JsonStorage.load()`.
- **`try / finally`**: `JsonStorage.save()` always removes its temporary file.

## File processing

- Data files in `data/`: `users`, `rooms`, `tenants`, `requests`, `announcements`, `profiles`, `payments` and `notifications` (`.json`). Each file is created automatically the first time the app starts.

- Data is saved as JSON in `data/` using `with open(...)`, so it persists after a restart.
- **Missing file:** `JsonStorage` creates it automatically (empty list).
- **Corrupt file:** a backup is kept as `*.damaged` and a clear error page is shown, instead of silently erasing the data.
- **Safe saving:** data is written to a temporary file first and then swapped in, so a crash mid-save cannot corrupt the file.
- **Profile photos** are uploaded files saved in `static/uploads/profiles/` (written in binary mode with `with open(..., "wb")`). Only real JPG/PNG/WEBP images up to 2 MB are accepted: the first bytes of the file are checked, not just the file name. The file is renamed to `<tenant id>_<random>.jpg` so an upload can never overwrite app files. Uploaded photos are not committed to Git (`.gitignore`).
- IDs are random (e.g. `t3f9a1c`) so a deleted tenant's ID is never reused.
- Archived items are saved with an `archived_on` date. Before each page loads, `purge_expired()` deletes anything archived `Archivable.ARCHIVE_DAYS` (30) days ago or more. Change that one constant to keep items longer.

## Diagrams

### UML class diagram
![UML class diagram](docs/uml-class-diagram.png)

### Login and role flow
![Login and role flow](docs/login-flow.png)
