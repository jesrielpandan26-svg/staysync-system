from abc import ABC, abstractmethod
from datetime import date

from werkzeug.security import check_password_hash

from core.exceptions import InvalidInputError


# ---------------------------------------------------------------- User
class User:
    """A login account. role is 'admin' or 'tenant'."""

    def __init__(self, user_id, username, password_hash, role, tenant_id=None):
        self._user_id = user_id
        self._username = username
        self._password_hash = password_hash
        self._role = role
        self._tenant_id = tenant_id

    # Read-only properties (encapsulation)
    @property
    def user_id(self):
        return self._user_id

    @property
    def username(self):
        return self._username

    @property
    def role(self):
        return self._role

    @property
    def tenant_id(self):
        return self._tenant_id

    def verify_password(self, pw: str) -> bool:
        return check_password_hash(self._password_hash, pw)

    def to_dict(self) -> dict:
        return {
            "user_id": self._user_id,
            "username": self._username,
            "password_hash": self._password_hash,
            "role": self._role,
            "tenant_id": self._tenant_id,
        }

    @staticmethod
    def from_dict(data: dict) -> "User":
        return User(
            data["user_id"],
            data["username"],
            data["password_hash"],
            data["role"],
            data.get("tenant_id"),
        )


# -------------------------------------------------------------- Tenant
class Tenant(ABC):
    """Abstract base class. Each tenant type computes its bill differently."""

    def __init__(self, tenant_id, name, contact_number, room_number,
                 move_in_date, payment_status="Unpaid"):
        self._tenant_id = tenant_id
        self._name = name
        self._contact_number = contact_number
        self._room_number = room_number
        self._move_in_date = move_in_date
        self._payment_status = payment_status

    # Properties
    @property
    def tenant_id(self):
        return self._tenant_id

    @property
    def name(self):
        return self._name

    @name.setter
    def name(self, value):
        if not value or not value.strip():
            raise InvalidInputError("Name cannot be empty.")
        self._name = value.strip()

    @property
    def contact_number(self):
        return self._contact_number

    @property
    def room_number(self):
        return self._room_number

    @property
    def move_in_date(self):
        return self._move_in_date

    @property
    def payment_status(self):
        return self._payment_status

    def mark_paid(self):
        self._payment_status = "Paid"

    # Polymorphism: every subclass must implement this
    @abstractmethod
    def compute_monthly_bill(self, base_rate: float) -> float:
        pass

    def to_dict(self) -> dict:
        return {
            "tenant_id": self._tenant_id,
            "name": self._name,
            "contact_number": self._contact_number,
            "room_number": self._room_number,
            "move_in_date": self._move_in_date,
            "payment_status": self._payment_status,
            "tenant_type": self.__class__.__name__,
        }

    @staticmethod
    def from_dict(data: dict) -> "Tenant":
        """Factory: rebuild the correct subclass from saved JSON."""
        kind = data.get("tenant_type")
        common = (
            data["tenant_id"], data["name"], data["contact_number"],
            data["room_number"], data["move_in_date"],
            data.get("payment_status", "Unpaid"),
        )
        if kind == "RegularTenant":
            return RegularTenant(*common, float(data.get("deposit", 0)))
        if kind == "StudentTenant":
            return StudentTenant(*common, data.get("school", ""),
                                 float(data.get("discount_rate", 0)))
        if kind == "BedspaceTenant":
            return BedspaceTenant(*common, int(data.get("bed_number", 1)))
        raise InvalidInputError(f"Unknown tenant type: {kind}")


class RegularTenant(Tenant):
    def __init__(self, tenant_id, name, contact_number, room_number,
                 move_in_date, payment_status, deposit):
        super().__init__(tenant_id, name, contact_number, room_number,
                         move_in_date, payment_status)
        self._deposit = deposit

    def compute_monthly_bill(self, base_rate: float) -> float:
        return base_rate

    def to_dict(self) -> dict:
        data = super().to_dict()
        data["deposit"] = self._deposit
        return data


class StudentTenant(Tenant):
    def __init__(self, tenant_id, name, contact_number, room_number,
                 move_in_date, payment_status, school, discount_rate):
        super().__init__(tenant_id, name, contact_number, room_number,
                         move_in_date, payment_status)
        if not 0 <= discount_rate <= 1:
            raise InvalidInputError("Discount rate must be between 0 and 1.")
        self._school = school
        self._discount_rate = discount_rate

    def compute_monthly_bill(self, base_rate: float) -> float:
        return base_rate * (1 - self._discount_rate)

    def to_dict(self) -> dict:
        data = super().to_dict()
        data["school"] = self._school
        data["discount_rate"] = self._discount_rate
        return data


class BedspaceTenant(Tenant):
    BEDS_PER_ROOM = 4  # assumption: a bedspace is a quarter of the room rate

    def __init__(self, tenant_id, name, contact_number, room_number,
                 move_in_date, payment_status, bed_number):
        super().__init__(tenant_id, name, contact_number, room_number,
                         move_in_date, payment_status)
        self._bed_number = bed_number

    def compute_monthly_bill(self, base_rate: float) -> float:
        return base_rate / self.BEDS_PER_ROOM

    def to_dict(self) -> dict:
        data = super().to_dict()
        data["bed_number"] = self._bed_number
        return data


# ---------------------------------------------------------------- Room
class Room:
    def __init__(self, room_number, capacity, monthly_rate):
        if capacity < 1:
            raise InvalidInputError("Capacity must be at least 1.")
        if monthly_rate < 0:
            raise InvalidInputError("Monthly rate cannot be negative.")
        self._room_number = room_number
        self._capacity = capacity
        self._monthly_rate = monthly_rate

    @property
    def room_number(self):
        return self._room_number

    @property
    def capacity(self):
        return self._capacity

    @property
    def monthly_rate(self):
        return self._monthly_rate

    def to_dict(self) -> dict:
        return {
            "room_number": self._room_number,
            "capacity": self._capacity,
            "monthly_rate": self._monthly_rate,
        }

    @staticmethod
    def from_dict(data: dict) -> "Room":
        return Room(data["room_number"], int(data["capacity"]),
                    float(data["monthly_rate"]))


# --------------------------------------------------- MaintenanceRequest
class MaintenanceRequest:
    STATUSES = ("Pending", "In Progress", "Resolved")

    def __init__(self, request_id, tenant_id, category, description,
                 date_reported=None, status="Pending", admin_note=""):
        self._request_id = request_id
        self._tenant_id = tenant_id
        self._category = category
        self._description = description
        self._date_reported = date_reported or date.today().isoformat()
        self._status = status
        self._admin_note = admin_note

    @property
    def request_id(self):
        return self._request_id

    @property
    def tenant_id(self):
        return self._tenant_id

    @property
    def status(self):
        return self._status

    @status.setter
    def status(self, value):
        if value not in self.STATUSES:
            raise InvalidInputError(f"Status must be one of {self.STATUSES}.")
        self._status = value

    @property
    def admin_note(self):
        return self._admin_note

    @admin_note.setter
    def admin_note(self, value):
        self._admin_note = value

    def to_dict(self) -> dict:
        return {
            "request_id": self._request_id,
            "tenant_id": self._tenant_id,
            "category": self._category,
            "description": self._description,
            "date_reported": self._date_reported,
            "status": self._status,
            "admin_note": self._admin_note,
        }

    @staticmethod
    def from_dict(data: dict) -> "MaintenanceRequest":
        return MaintenanceRequest(
            data["request_id"], data["tenant_id"], data["category"],
            data["description"], data.get("date_reported"),
            data.get("status", "Pending"), data.get("admin_note", ""),
        )


# -------------------------------------------------------- Announcement
class Announcement:
    def __init__(self, announcement_id, title, message, date_posted=None):
        if not title or not message:
            raise InvalidInputError("Title and message are required.")
        self._announcement_id = announcement_id
        self._title = title
        self._message = message
        self._date_posted = date_posted or date.today().isoformat()

    @property
    def announcement_id(self):
        return self._announcement_id

    def to_dict(self) -> dict:
        return {
            "announcement_id": self._announcement_id,
            "title": self._title,
            "message": self._message,
            "date_posted": self._date_posted,
        }

    @staticmethod
    def from_dict(data: dict) -> "Announcement":
        return Announcement(data["announcement_id"], data["title"],
                            data["message"], data.get("date_posted"))