"""Manager (service) classes: the business rules between the web pages and the JSON files."""
import math
import os
import uuid
from datetime import date

from werkzeug.security import generate_password_hash

from core.exceptions import (
    AuthenticationError, PermissionDeniedError, DuplicateTenantError,
    TenantNotFoundError, RoomFullError, InvalidInputError,
)
from core.models import (
    User, Tenant, Room, BedspaceTenant, MaintenanceRequest, Announcement, Profile,
    Payment,
)


# ------------------------------------------------------------ helpers
def _next_id(prefix):
    """Return a new unique id such as 't3f9a1c' (prefix + 6 random hex digits).

    Random ids are never reused. With the old "largest number + 1" rule,
    deleting the newest tenant and adding another one gave the new tenant the
    SAME id, so they inherited the old tenant's maintenance requests.
    """
    return f"{prefix}{uuid.uuid4().hex[:6]}"


def _to_float(value, label, default=None):
    """Convert a form value to float, or raise InvalidInputError with a friendly message."""
    if value in (None, ""):
        if default is not None:
            return default
        raise InvalidInputError(f"{label} is required.")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise InvalidInputError(f"{label} must be a number.")
    if not math.isfinite(number):          # rejects nan and inf
        raise InvalidInputError(f"{label} must be a number.")
    return number


def _to_int(value, label):
    """Convert a form value to int, or raise InvalidInputError with a friendly message."""
    try:
        return int(value)
    except (TypeError, ValueError):
        raise InvalidInputError(f"{label} must be a whole number.")


# -------------------------------------------------------- AuthManager
class AuthManager:
    """Handles login accounts: logging in, creating accounts and checking roles."""
    ROLES = ("admin", "tenant")

    def __init__(self, storage):
        """Keep the storage that holds users.json."""
        self._storage = storage

    def login(self, username, password) -> User:
        """Return the User if the username and password match, else raise AuthenticationError."""
        wanted = (username or "").strip().lower()   # usernames are not case-sensitive
        for record in self._storage.load():
            if record.get("username", "").lower() == wanted:
                user = User.from_dict(record)
                if user.verify_password(password):
                    return user
        raise AuthenticationError("Wrong username or password")

    def username_taken(self, username) -> bool:
        """Return True if another account already uses this username (any letter case)."""
        wanted = (username or "").strip().lower()
        return any(r.get("username", "").lower() == wanted
                   for r in self._storage.load())

    def register(self, data) -> User:
        """Validate the data, hash the password and save a new User."""
        username = (data.get("username") or "").strip()
        password = data.get("password") or ""
        role = data.get("role")
        tenant_id = data.get("tenant_id")

        if not username:
            raise InvalidInputError("Username is required.")
        if len(password) < 6:
            raise InvalidInputError("Password must be at least 6 characters.")
        if role not in self.ROLES:
            raise InvalidInputError("Invalid role.")
        if role == "tenant" and not tenant_id:
            raise InvalidInputError("A tenant account must be linked to a tenant.")
        if self.username_taken(username):
            raise InvalidInputError(f"Username '{username}' is already taken.")

        records = self._storage.load()
        user = User(_next_id("u"), username,
                    generate_password_hash(password), role, tenant_id)
        records.append(user.to_dict())
        self._storage.save(records)
        return user

    def remove_for_tenant(self, tenant_id) -> None:
        """Delete the login account linked to a tenant."""
        records = [r for r in self._storage.load()
                   if r.get("tenant_id") != tenant_id]
        self._storage.save(records)

    def require_role(self, user, required_role):
        """Raise PermissionDeniedError unless the user is logged in with the given role."""
        if not user:
            raise PermissionDeniedError("You must be logged in.")
        if user.get("role") != required_role:
            raise PermissionDeniedError("Access Denied.")


# -------------------------------------------------------- RoomManager
class RoomManager:
    """Business rules for rooms: add, list, delete and capacity checks."""
    def __init__(self, storage, tenant_storage):
        """Keep the room storage, plus tenant storage to count occupants."""
        self._storage = storage
        self._tenant_storage = tenant_storage  # used to count occupants

    def list_rooms(self) -> list:
        """Return every room as a Room object."""
        return [Room.from_dict(r) for r in self._storage.load()]

    def get_room(self, number) -> Room:
        """Return one Room by number, or raise InvalidInputError if it does not exist."""
        for record in self._storage.load():
            if record["room_number"] == str(number):
                return Room.from_dict(record)
        raise InvalidInputError(f"Room {number} does not exist.")

    def add_room(self, data) -> Room:
        """Validate the form data and save a new Room."""
        number = (data.get("room_number") or "").strip()
        if not number:
            raise InvalidInputError("Room number is required.")
        records = self._storage.load()
        if any(r["room_number"] == number for r in records):
            raise InvalidInputError(f"Room {number} already exists.")
        room = Room(number,
                    _to_int(data.get("capacity"), "Capacity"),
                    _to_float(data.get("monthly_rate"), "Monthly rate"))
        records.append(room.to_dict())
        self._storage.save(records)
        return room

    def delete_room(self, number) -> None:
        """Delete a room; refuses if tenants still live in it."""
        if self.occupancy(number) > 0:
            raise InvalidInputError("Cannot delete a room that still has tenants.")
        self.get_room(number)  # raises if it does not exist
        records = [r for r in self._storage.load()
                   if r["room_number"] != str(number)]
        self._storage.save(records)

    def occupancy(self, number, exclude_id=None) -> int:
        """Count the tenants in a room (optionally ignoring one tenant being edited)."""
        return sum(1 for t in self._tenant_storage.load()
                   if t["room_number"] == str(number)
                   and t["tenant_id"] != exclude_id
                   and not t.get("archived_on"))   # archived tenants free their space

    def has_space(self, number, exclude_id=None) -> bool:
        """Return True if the room has fewer tenants than its capacity."""
        room = self.get_room(number)
        return self.occupancy(number, exclude_id) < room.capacity


# ------------------------------------------------------ TenantManager
class TenantManager:
    """Business rules for tenants: CRUD, search, billing and validation."""
    TYPES = ("RegularTenant", "StudentTenant", "BedspaceTenant")

    def __init__(self, storage, room_manager):
        """Keep the tenant storage and the RoomManager used to check capacity."""
        self._storage = storage
        self._rooms = room_manager  # UML: "checks capacity"

    # ---- reading
    def list_tenants(self, include_archived=False) -> list:
        """Return the active tenants (or all, if include_archived) as Tenant subclasses."""
        tenants = [Tenant.from_dict(r) for r in self._storage.load()]
        if include_archived:
            return tenants
        return [t for t in tenants if not t.is_archived]

    def list_archived(self) -> list:
        """Return only the archived tenants, newest archive first."""
        archived = [t for t in self.list_tenants(include_archived=True) if t.is_archived]
        return sorted(archived, key=lambda t: t.archived_on, reverse=True)

    def get_tenant(self, tenant_id) -> Tenant:
        """Return one tenant by id, or raise TenantNotFoundError."""
        for record in self._storage.load():
            if record["tenant_id"] == tenant_id:
                return Tenant.from_dict(record)
        raise TenantNotFoundError(f"Tenant {tenant_id} was not found.")

    def search_tenants(self, keyword) -> list:
        """Return tenants whose id, name, room or contact contains the keyword."""
        key = (keyword or "").strip().lower()
        return [t for t in self.list_tenants()
                if key in t.tenant_id.lower()
                or key in t.name.lower()
                or key in t.room_number.lower()
                or key in t.contact_number.lower()]

    def monthly_bill(self, tenant) -> float:
        """Polymorphism in action: each tenant type computes its own bill."""
        rate = self._rooms.get_room(tenant.room_number).monthly_rate
        return tenant.compute_monthly_bill(rate)

    # ---- writing
    def add_tenant(self, data) -> Tenant:
        """Validate the data, give it a new id and save the new tenant."""
        records = self._storage.load()
        tenant_id = _next_id("t")
        tenant = self._build(data, tenant_id)
        records.append(tenant.to_dict())
        self._storage.save(records)
        return tenant

    def update_tenant(self, tenant_id, data) -> Tenant:
        """Apply edited fields to an existing tenant, re-validate and save."""
        if self.get_tenant(tenant_id).is_archived:
            raise InvalidInputError("Restore this tenant from the archive before editing.")
        existing = self.get_tenant(tenant_id).to_dict()
        editable = ("name", "contact_number", "room_number", "move_in_date",
                    "deposit", "school", "discount_rate", "bed_number")
        for key in editable:
            if key in data:                # a blank value is applied too, so it can clear a field
                existing[key] = data[key]
        tenant = self._build(existing, tenant_id, skip_id=tenant_id)

        records = [tenant.to_dict() if r["tenant_id"] == tenant_id else r
                   for r in self._storage.load()]
        self._storage.save(records)
        return tenant

    def _save_one(self, tenant) -> None:
        """Replace one saved tenant with this updated object."""
        records = [tenant.to_dict() if r["tenant_id"] == tenant.tenant_id else r
                   for r in self._storage.load()]
        self._storage.save(records)

    def archive_tenant(self, tenant_id) -> Tenant:
        """Move a tenant to the archive. Their space in the room is freed."""
        tenant = self.get_tenant(tenant_id)
        tenant.archive()            # Archivable method; raises if already archived
        self._save_one(tenant)
        return tenant

    def restore_tenant(self, tenant_id) -> Tenant:
        """Bring a tenant back from the archive, if their room/bed is still free."""
        tenant = self.get_tenant(tenant_id)
        if not tenant.is_archived:
            raise InvalidInputError("This tenant is not in the archive.")
        # _build re-checks every rule: room exists, room not full, bed free, no duplicate
        restored = self._build(tenant.to_dict(), tenant_id, skip_id=tenant_id)
        self._save_one(restored)    # a freshly built tenant is not archived
        return restored

    def purge_expired(self) -> list:
        """Delete for good every tenant archived ARCHIVE_DAYS or more ago. Returns their ids."""
        expired = [t.tenant_id for t in self.list_archived() if t.is_expired()]
        if expired:
            self._storage.save([r for r in self._storage.load()
                                if r["tenant_id"] not in expired])
        return expired

    def delete_tenant(self, tenant_id) -> None:
        """Delete a tenant for good, or raise TenantNotFoundError if missing."""
        self.get_tenant(tenant_id)  # raises if missing
        records = [r for r in self._storage.load()
                   if r["tenant_id"] != tenant_id]
        self._storage.save(records)

    def mark_paid(self, tenant_id) -> None:
        """Set a tenant's payment status to Paid and save."""
        tenant = self.get_tenant(tenant_id)
        tenant.mark_paid()
        self._save_one(tenant)

    def reset_for_new_month(self, payment_manager) -> int:
        """Set 'Paid' tenants back to 'Unpaid' when their last payment was for an
        earlier month. Returns how many were reset."""
        this_month = PaymentManager.current_month()
        reset = 0
        for tenant in self.list_tenants():
            last = payment_manager.latest_month(tenant.tenant_id)
            if tenant.payment_status == "Paid" and last and last < this_month:
                tenant.mark_unpaid()
                self._save_one(tenant)
                reset += 1
        return reset

    # ---- validation + object creation (shared by add and update)
    def _build(self, data, tenant_id, skip_id=None) -> Tenant:
        """Check every rule (duplicates, room space, type fields) and build the Tenant object."""
        name = (data.get("name") or "").strip()
        contact = (data.get("contact_number") or "").strip()
        room_number = str(data.get("room_number") or "").strip()
        move_in = (data.get("move_in_date") or "").strip()
        kind = data.get("tenant_type")

        if not name:
            raise InvalidInputError("Name is required.")
        if not contact:
            raise InvalidInputError("Contact number is required.")
        if kind not in self.TYPES:
            raise InvalidInputError("Please choose a tenant type.")
        try:
            date.fromisoformat(move_in)
        except ValueError:
            raise InvalidInputError("Move-in date is invalid.")

        for other in self.list_tenants():
            if (other.tenant_id != skip_id
                    and other.name.lower() == name.lower()
                    and other.contact_number == contact):
                raise DuplicateTenantError(
                    f"{name} with contact {contact} is already registered.")

        room = self._rooms.get_room(room_number)  # raises if missing
        if not self._rooms.has_space(room_number, exclude_id=skip_id):
            raise RoomFullError(f"Room {room_number} is full.")

        record = {
            "tenant_id": tenant_id, "name": name, "contact_number": contact,
            "room_number": room_number, "move_in_date": move_in,
            "payment_status": data.get("payment_status", "Unpaid"),
            "tenant_type": kind,
        }

        if kind == "RegularTenant":
            deposit = _to_float(data.get("deposit"), "Deposit", default=0.0)
            if deposit < 0:
                raise InvalidInputError("Deposit cannot be negative.")
            record["deposit"] = deposit

        elif kind == "StudentTenant":
            school = (data.get("school") or "").strip()
            if not school:
                raise InvalidInputError("School is required for student tenants.")
            record["school"] = school
            record["discount_rate"] = _to_float(
                data.get("discount_rate"), "Discount", default=0.0)

        else:  # BedspaceTenant
            bed = _to_int(data.get("bed_number"), "Bed number")
            if not 1 <= bed <= room.capacity:
                raise InvalidInputError(
                    f"Bed number must be between 1 and {room.capacity}.")
            for other in self.list_tenants():
                if (isinstance(other, BedspaceTenant)
                        and other.tenant_id != skip_id
                        and other.room_number == room_number
                        and other.to_dict()["bed_number"] == bed):
                    raise InvalidInputError(
                        f"Bed {bed} in room {room_number} is already taken.")
            record["bed_number"] = bed

        return Tenant.from_dict(record)  # model constructors validate too
    
    

# ------------------------------------------------------ RequestManager
class RequestManager:
    """Business rules for maintenance requests."""
    CATEGORIES = ("Plumbing", "Electrical", "Furniture", "Cleaning",
                  "Internet", "Other")

    def __init__(self, storage):
        """Keep the storage that holds requests.json."""
        self._storage = storage

    def submit(self, data) -> MaintenanceRequest:
        """Validate and save a new request from a tenant."""
        tenant_id = data.get("tenant_id")
        category = data.get("category")
        description = (data.get("description") or "").strip()

        if not tenant_id:
            raise InvalidInputError("A request must belong to a tenant.")
        if category not in self.CATEGORIES:
            raise InvalidInputError("Please choose a category.")
        if len(description) < 5:
            raise InvalidInputError("Please describe the problem (at least 5 characters).")

        records = self._storage.load()
        request = MaintenanceRequest(_next_id("r"),
                                     tenant_id, category, description)
        records.append(request.to_dict())
        self._storage.save(records)
        return request

    def list_requests(self, tenant_id=None, include_archived=False) -> list:
        """Active requests (admin), or all of one tenant's requests. Newest first.

        A tenant still sees their own archived (resolved) requests as history.
        """
        requests = [MaintenanceRequest.from_dict(r) for r in self._storage.load()
                    if tenant_id is None or r["tenant_id"] == tenant_id]
        if tenant_id is None and not include_archived:
            requests = [r for r in requests if not r.is_archived]
        return list(reversed(requests))

    def list_archived(self) -> list:
        """Return only the archived requests, newest archive first."""
        archived = [r for r in self.list_requests(include_archived=True) if r.is_archived]
        return sorted(archived, key=lambda r: r.archived_on, reverse=True)

    def get_request(self, request_id) -> MaintenanceRequest:
        """Return one request by id, or raise InvalidInputError."""
        for record in self._storage.load():
            if record["request_id"] == request_id:
                return MaintenanceRequest.from_dict(record)
        raise InvalidInputError(f"Request {request_id} was not found.")

    def _save_one(self, request) -> None:
        """Replace one saved request with this updated object."""
        records = [request.to_dict() if r["request_id"] == request.request_id
                   else r for r in self._storage.load()]
        self._storage.save(records)

    def update_status(self, request_id, status) -> None:
        """Change a request's status (the model checks it is allowed)."""
        request = self.get_request(request_id)
        request.status = status  # the model validates the value
        if status == "Resolved" and not request.is_archived:
            request.archive()    # a fixed problem moves to the archive automatically
        self._save_one(request)

    def reopen(self, request_id) -> None:
        """Take a request out of the archive and set it back to Pending."""
        request = self.get_request(request_id)
        if not request.is_archived:
            raise InvalidInputError("This request is not in the archive.")
        request.unarchive()
        request.status = "Pending"
        self._save_one(request)

    def delete_request(self, request_id) -> None:
        """Delete a request for good."""
        self.get_request(request_id)  # raises if missing
        self._storage.save([r for r in self._storage.load()
                            if r["request_id"] != request_id])

    def purge_expired(self) -> int:
        """Delete for good every request archived ARCHIVE_DAYS or more ago. Returns how many."""
        expired = {r.request_id for r in self.list_archived() if r.is_expired()}
        if expired:
            self._storage.save([r for r in self._storage.load()
                                if r["request_id"] not in expired])
        return len(expired)

    def add_note(self, request_id, note) -> None:
        """Save the owner's note on a request."""
        request = self.get_request(request_id)
        request.admin_note = (note or "").strip()
        self._save_one(request)


# ------------------------------------------------- AnnouncementManager
class AnnouncementManager:
    """Business rules for announcements posted by the owner."""
    def __init__(self, storage):
        """Keep the storage that holds announcements.json."""
        self._storage = storage

    def post(self, data) -> Announcement:
        """Create and save a new announcement."""
        records = self._storage.load()
        announcement = Announcement(
            _next_id("a"),
            (data.get("title") or "").strip(),
            (data.get("message") or "").strip(),
        )  # the model rejects an empty title or message
        records.append(announcement.to_dict())
        self._storage.save(records)
        return announcement

    def list_all(self) -> list:
        """Newest first."""
        return list(reversed([Announcement.from_dict(r)
                              for r in self._storage.load()]))

    def delete(self, announcement_id) -> None:
        """Delete an announcement, or raise InvalidInputError if missing."""
        records = self._storage.load()
        kept = [r for r in records if r["announcement_id"] != announcement_id]
        if len(kept) == len(records):
            raise InvalidInputError("Announcement not found.")
        self._storage.save(kept)


# ------------------------------------------------------ ProfileManager
class ProfileManager:
    """Business rules for tenant profiles and their photo files."""
    MAX_PHOTO_BYTES = 2 * 1024 * 1024          # 2 MB
    # first bytes ("magic numbers") that real image files start with
    IMAGE_SIGNATURES = {"jpg": (b"\xff\xd8\xff",), "png": (b"\x89PNG\r\n\x1a\n",),
                        "webp": (b"RIFF",)}

    def __init__(self, storage, photo_folder):
        """Keep profiles.json storage and the folder where photos are saved."""
        self._storage = storage
        self._photo_folder = photo_folder
        os.makedirs(photo_folder, exist_ok=True)

    def get_profile(self, tenant_id):
        """Return the tenant's Profile, or None if they have not set it up yet."""
        for record in self._storage.load():
            if record["tenant_id"] == tenant_id:
                return Profile.from_dict(record)
        return None

    def has_profile(self, tenant_id) -> bool:
        """True if the tenant has finished setting up their profile."""
        return self.get_profile(tenant_id) is not None

    def save_profile(self, tenant_id, data, photo_file=None) -> Profile:
        """Create or update a tenant's profile. A photo is required the first time.

        photo_file is an uploaded file (it has .filename and .read()); it may be
        empty when updating, in which case the old photo is kept.
        """
        old = self.get_profile(tenant_id)
        has_new_photo = photo_file is not None and photo_file.filename
        if not has_new_photo and (old is None or old.photo is None):
            raise InvalidInputError("Please upload a profile photo.")

        # Build the Profile first: its constructor validates the text fields,
        # so we never save a photo for a form that has errors.
        profile = Profile(tenant_id, data.get("home_address"),
                          data.get("emergency_name"), data.get("emergency_number"),
                          old.photo if old else None)
        if has_new_photo:
            new_photo = self._save_photo(tenant_id, photo_file)
            profile = Profile(tenant_id, profile.home_address, profile.emergency_name,
                              profile.emergency_number, new_photo)
            if old and old.photo:
                self._delete_photo(old.photo)   # replace the old picture

        records = [r for r in self._storage.load() if r["tenant_id"] != tenant_id]
        records.append(profile.to_dict())
        self._storage.save(records)
        return profile

    def delete_for_tenant(self, tenant_id) -> None:
        """Delete a tenant's profile and photo (used when a tenant is deleted for good)."""
        profile = self.get_profile(tenant_id)
        if profile is None:
            return
        if profile.photo:
            self._delete_photo(profile.photo)
        self._storage.save([r for r in self._storage.load()
                            if r["tenant_id"] != tenant_id])

    def _save_photo(self, tenant_id, photo_file) -> str:
        """Check the upload is a real JPG/PNG/WEBP under 2 MB, save it, return its file name."""
        ext = os.path.splitext(photo_file.filename)[1].lower().lstrip(".")
        ext = "jpg" if ext == "jpeg" else ext
        if ext not in self.IMAGE_SIGNATURES:
            raise InvalidInputError("Photo must be a JPG, PNG or WEBP image.")
        content = photo_file.read()
        if len(content) > self.MAX_PHOTO_BYTES:
            raise InvalidInputError("Photo is too large (maximum 2 MB).")
        if not content.startswith(self.IMAGE_SIGNATURES[ext]) or \
                (ext == "webp" and content[8:12] != b"WEBP"):
            raise InvalidInputError("That file is not a real image.")
        # our own file name: never trust the uploaded name (it could be "../../app.py")
        name = f"{tenant_id}_{uuid.uuid4().hex[:8]}.{ext}"
        with open(os.path.join(self._photo_folder, name), "wb") as file:
            file.write(content)
        return name

    def _delete_photo(self, name) -> None:
        """Delete a photo file; ignore it if it is already gone."""
        try:
            os.remove(os.path.join(self._photo_folder, name))
        except FileNotFoundError:
            pass


# ------------------------------------------------------ PaymentManager
class PaymentManager:
    """Records rent payments and answers 'did this tenant pay this month?'."""

    def __init__(self, storage):
        """Keep the storage that holds payments.json."""
        self._storage = storage

    @staticmethod
    def current_month() -> str:
        """This month as 'YYYY-MM'."""
        return date.today().strftime("%Y-%m")

    def list_for_tenant(self, tenant_id) -> list:
        """All of one tenant's payments, newest month first."""
        payments = [Payment.from_dict(r) for r in self._storage.load()
                    if r["tenant_id"] == tenant_id]
        return sorted(payments, key=lambda p: p.month, reverse=True)

    def latest_month(self, tenant_id):
        """The newest month this tenant paid for ('YYYY-MM'), or None."""
        payments = self.list_for_tenant(tenant_id)
        return payments[0].month if payments else None

    def is_paid(self, tenant_id, month=None) -> bool:
        """True if the tenant has paid for the month (default: this month)."""
        month = month or self.current_month()
        return any(p.month == month for p in self.list_for_tenant(tenant_id))

    def record_payment(self, tenant_id, amount, month=None) -> Payment:
        """Save a payment for a month (default: this month). Refuses to pay a month twice."""
        month = month or self.current_month()
        if self.is_paid(tenant_id, month):
            raise InvalidInputError(f"Rent for {month} is already marked as paid.")
        records = self._storage.load()
        payment = Payment(_next_id("p"), tenant_id, month, float(amount))
        records.append(payment.to_dict())
        self._storage.save(records)
        return payment

    def delete_for_tenant(self, tenant_id) -> None:
        """Delete a tenant's payment history (when the tenant is deleted for good)."""
        self._storage.save([r for r in self._storage.load() if r["tenant_id"] != tenant_id])


# ------------------------------------------------- NotificationManager
class NotificationManager:
    """Remembers what each user has already seen, to show 'new' badges in the sidebar."""

    def __init__(self, storage):
        """Keep the storage that holds notifications.json."""
        self._storage = storage

    def _get(self, user_id) -> dict:
        """This user's saved 'seen' state (empty if none yet)."""
        for record in self._storage.load():
            if record["user_id"] == user_id:
                return record
        return {"user_id": user_id, "seen_announcements": [], "seen_requests": {}}

    def _put(self, state) -> None:
        """Save this user's 'seen' state."""
        records = [r for r in self._storage.load() if r["user_id"] != state["user_id"]]
        records.append(state)
        self._storage.save(records)

    @staticmethod
    def _version(request) -> str:
        """A short text that changes whenever the owner changes a request's status or note."""
        return f"{request.status}|{request.admin_note}"

    def unread_announcements(self, user_id, announcements) -> int:
        """How many announcements this user has not opened yet."""
        seen = set(self._get(user_id)["seen_announcements"])
        return sum(1 for a in announcements if a.announcement_id not in seen)

    def mark_announcements_seen(self, user_id, announcements) -> None:
        """Remember that the user has now seen these announcements."""
        state = self._get(user_id)
        state["seen_announcements"] = [a.announcement_id for a in announcements]
        self._put(state)

    def updated_requests(self, user_id, requests) -> int:
        """How many of the tenant's requests the owner changed since the tenant last looked."""
        seen = self._get(user_id)["seen_requests"]
        changed = 0
        for r in requests:
            touched_by_owner = r.status != "Pending" or r.admin_note
            if touched_by_owner and seen.get(r.request_id) != self._version(r):
                changed += 1
        return changed

    def mark_requests_seen(self, user_id, requests) -> None:
        """Remember the current status/note of each request as seen."""
        state = self._get(user_id)
        state["seen_requests"] = {r.request_id: self._version(r) for r in requests}
        self._put(state)
