from datetime import date

from werkzeug.security import generate_password_hash

from core.exceptions import (
    AuthenticationError, PermissionDeniedError, DuplicateTenantError,
    TenantNotFoundError, RoomFullError, InvalidInputError,
)
from core.models import (
    User, Tenant, Room, BedspaceTenant, MaintenanceRequest, Announcement,
)


# ------------------------------------------------------------ helpers
def _next_id(records, key, prefix):
    """Next id like t1, t2, t3 ... based on the largest existing number."""
    numbers = []
    for record in records:
        try:
            numbers.append(int(str(record[key])[len(prefix):]))
        except (KeyError, ValueError):
            pass
    return f"{prefix}{max(numbers, default=0) + 1}"


def _to_float(value, label, default=None):
    if value in (None, ""):
        if default is not None:
            return default
        raise InvalidInputError(f"{label} is required.")
    try:
        return float(value)
    except (TypeError, ValueError):
        raise InvalidInputError(f"{label} must be a number.")


def _to_int(value, label):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise InvalidInputError(f"{label} must be a whole number.")


# -------------------------------------------------------- AuthManager
class AuthManager:
    ROLES = ("admin", "tenant")

    def __init__(self, storage):
        self._storage = storage

    def login(self, username, password) -> User:
        for record in self._storage.load():
            if record.get("username") == username:
                user = User.from_dict(record)
                if user.verify_password(password):
                    return user
        raise AuthenticationError("Wrong username or password")

    def username_taken(self, username) -> bool:
        wanted = (username or "").strip().lower()
        return any(r.get("username", "").lower() == wanted
                   for r in self._storage.load())

    def register(self, data) -> User:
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
        user = User(_next_id(records, "user_id", "u"), username,
                    generate_password_hash(password), role, tenant_id)
        records.append(user.to_dict())
        self._storage.save(records)
        return user

    def remove_for_tenant(self, tenant_id) -> None:
        records = [r for r in self._storage.load()
                   if r.get("tenant_id") != tenant_id]
        self._storage.save(records)

    def require_role(self, user, required_role):
        if not user:
            raise PermissionDeniedError("You must be logged in.")
        if user.get("role") != required_role:
            raise PermissionDeniedError("Access Denied.")


# -------------------------------------------------------- RoomManager
class RoomManager:
    def __init__(self, storage, tenant_storage):
        self._storage = storage
        self._tenant_storage = tenant_storage  # used to count occupants

    def list_rooms(self) -> list:
        return [Room.from_dict(r) for r in self._storage.load()]

    def get_room(self, number) -> Room:
        for record in self._storage.load():
            if record["room_number"] == str(number):
                return Room.from_dict(record)
        raise InvalidInputError(f"Room {number} does not exist.")

    def add_room(self, data) -> Room:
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
        if self.occupancy(number) > 0:
            raise InvalidInputError("Cannot delete a room that still has tenants.")
        self.get_room(number)  # raises if it does not exist
        records = [r for r in self._storage.load()
                   if r["room_number"] != str(number)]
        self._storage.save(records)

    def occupancy(self, number, exclude_id=None) -> int:
        return sum(1 for t in self._tenant_storage.load()
                   if t["room_number"] == str(number)
                   and t["tenant_id"] != exclude_id)

    def has_space(self, number, exclude_id=None) -> bool:
        room = self.get_room(number)
        return self.occupancy(number, exclude_id) < room.capacity


# ------------------------------------------------------ TenantManager
class TenantManager:
    TYPES = ("RegularTenant", "StudentTenant", "BedspaceTenant")

    def __init__(self, storage, room_manager):
        self._storage = storage
        self._rooms = room_manager  # UML: "checks capacity"

    # ---- reading
    def list_tenants(self) -> list:
        return [Tenant.from_dict(r) for r in self._storage.load()]

    def get_tenant(self, tenant_id) -> Tenant:
        for record in self._storage.load():
            if record["tenant_id"] == tenant_id:
                return Tenant.from_dict(record)
        raise TenantNotFoundError(f"Tenant {tenant_id} was not found.")

    def search_tenants(self, keyword) -> list:
        key = (keyword or "").strip().lower()
        return [t for t in self.list_tenants()
                if key in t.name.lower()
                or key in t.room_number.lower()
                or key in t.contact_number.lower()]

    def monthly_bill(self, tenant) -> float:
        """Polymorphism in action: each tenant type computes its own bill."""
        rate = self._rooms.get_room(tenant.room_number).monthly_rate
        return tenant.compute_monthly_bill(rate)

    # ---- writing
    def add_tenant(self, data) -> Tenant:
        records = self._storage.load()
        tenant_id = _next_id(records, "tenant_id", "t")
        tenant = self._build(data, tenant_id)
        records.append(tenant.to_dict())
        self._storage.save(records)
        return tenant

    def update_tenant(self, tenant_id, data) -> Tenant:
        existing = self.get_tenant(tenant_id).to_dict()
        editable = ("name", "contact_number", "room_number", "move_in_date",
                    "deposit", "school", "discount_rate", "bed_number")
        for key in editable:
            if data.get(key) not in (None, ""):
                existing[key] = data[key]
        tenant = self._build(existing, tenant_id, skip_id=tenant_id)

        records = [tenant.to_dict() if r["tenant_id"] == tenant_id else r
                   for r in self._storage.load()]
        self._storage.save(records)
        return tenant

    def delete_tenant(self, tenant_id) -> None:
        self.get_tenant(tenant_id)  # raises if missing
        records = [r for r in self._storage.load()
                   if r["tenant_id"] != tenant_id]
        self._storage.save(records)

    def mark_paid(self, tenant_id) -> None:
        tenant = self.get_tenant(tenant_id)
        tenant.mark_paid()
        records = [tenant.to_dict() if r["tenant_id"] == tenant_id else r
                   for r in self._storage.load()]
        self._storage.save(records)

    # ---- validation + object creation (shared by add and update)
    def _build(self, data, tenant_id, skip_id=None) -> Tenant:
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
    CATEGORIES = ("Plumbing", "Electrical", "Furniture", "Cleaning",
                  "Internet", "Other")

    def __init__(self, storage):
        self._storage = storage

    def submit(self, data) -> MaintenanceRequest:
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
        request = MaintenanceRequest(_next_id(records, "request_id", "r"),
                                     tenant_id, category, description)
        records.append(request.to_dict())
        self._storage.save(records)
        return request

    def list_requests(self, tenant_id=None) -> list:
        """All requests (admin) or only one tenant's. Newest first."""
        requests = [MaintenanceRequest.from_dict(r) for r in self._storage.load()
                    if tenant_id is None or r["tenant_id"] == tenant_id]
        return list(reversed(requests))

    def get_request(self, request_id) -> MaintenanceRequest:
        for record in self._storage.load():
            if record["request_id"] == request_id:
                return MaintenanceRequest.from_dict(record)
        raise InvalidInputError(f"Request {request_id} was not found.")

    def _save_one(self, request) -> None:
        records = [request.to_dict() if r["request_id"] == request.request_id
                   else r for r in self._storage.load()]
        self._storage.save(records)

    def update_status(self, request_id, status) -> None:
        request = self.get_request(request_id)
        request.status = status  # the model validates the value
        self._save_one(request)

    def add_note(self, request_id, note) -> None:
        request = self.get_request(request_id)
        request.admin_note = (note or "").strip()
        self._save_one(request)


# ------------------------------------------------- AnnouncementManager
class AnnouncementManager:
    def __init__(self, storage):
        self._storage = storage

    def post(self, data) -> Announcement:
        records = self._storage.load()
        announcement = Announcement(
            _next_id(records, "announcement_id", "a"),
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
        records = self._storage.load()
        kept = [r for r in records if r["announcement_id"] != announcement_id]
        if len(kept) == len(records):
            raise InvalidInputError("Announcement not found.")
        self._storage.save(kept)