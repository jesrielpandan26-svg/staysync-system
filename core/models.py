"""Data classes: User, Tenant (abstract) and its 3 subclasses, Room, MaintenanceRequest, Announcement."""
from abc import ABC, abstractmethod
import math
from datetime import date, timedelta

from werkzeug.security import check_password_hash

from core.exceptions import InvalidInputError


# ---------------------------------------------------------------- User
class User:
    """A login account. role is 'admin' or 'tenant'."""

    def __init__(self, user_id, username, password_hash, role, tenant_id=None):
        """Create a user. The password must already be hashed."""
        self._user_id = user_id
        self._username = username
        self._password_hash = password_hash
        self._role = role
        self._tenant_id = tenant_id

    # Read-only properties (encapsulation)
    @property
    def user_id(self):
        """The account's unique id."""
        return self._user_id

    @property
    def username(self):
        """The name used to log in."""
        return self._username

    @property
    def role(self):
        """'admin' or 'tenant'."""
        return self._role

    @property
    def tenant_id(self):
        """The linked tenant's id (None for the admin)."""
        return self._tenant_id

    def verify_password(self, pw: str) -> bool:
        """Return True if pw matches the stored hash."""
        return check_password_hash(self._password_hash, pw)

    def to_dict(self) -> dict:
        """Return the user as a dict for saving to JSON."""
        return {
            "user_id": self._user_id,
            "username": self._username,
            "password_hash": self._password_hash,
            "role": self._role,
            "tenant_id": self._tenant_id,
        }

    @staticmethod
    def from_dict(data: dict) -> "User":
        """Build a User from a saved JSON dict."""
        return User(
            data["user_id"],
            data["username"],
            data["password_hash"],
            data["role"],
            data.get("tenant_id"),
        )


# ----------------------------------------------------------- Archivable
class Archivable:
    """Mixin that gives a class a recycle-bin "archive".

    Archived items are hidden from the normal lists and are deleted for good
    ARCHIVE_DAYS days after they were archived. Tenant and MaintenanceRequest
    both inherit from this class, so the archive logic is written only once.
    A class using it must set self._archived_on (None or 'YYYY-MM-DD').
    """
    ARCHIVE_DAYS = 30  # change this number to keep archived items longer

    @property
    def archived_on(self):
        """Date it was archived ('YYYY-MM-DD'), or None if not archived."""
        return self._archived_on

    @property
    def is_archived(self):
        """True if this item is in the archive."""
        return self._archived_on is not None

    def archive(self):
        """Move this item to the archive, starting today."""
        if self.is_archived:
            raise InvalidInputError("This item is already in the archive.")
        self._archived_on = date.today().isoformat()

    def unarchive(self):
        """Take this item out of the archive."""
        self._archived_on = None

    def delete_date(self):
        """The date this item will be deleted for good (None if not archived)."""
        if not self.is_archived:
            return None
        return date.fromisoformat(self._archived_on) + timedelta(days=self.ARCHIVE_DAYS)

    def days_left(self):
        """Days until automatic deletion (0 means it will be deleted now)."""
        if not self.is_archived:
            return None
        return max((self.delete_date() - date.today()).days, 0)

    def is_expired(self):
        """True if it has been in the archive for ARCHIVE_DAYS days or more."""
        return self.is_archived and date.today() >= self.delete_date()


# -------------------------------------------------------------- Tenant
class Tenant(Archivable, ABC):
    """Abstract base class. Each tenant type computes its bill differently."""

    def __init__(self, tenant_id, name, contact_number, room_number,
                 move_in_date, payment_status="Unpaid"):
        """Store the details every tenant type shares. New tenants are not archived."""
        self._tenant_id = tenant_id
        self._name = name
        self._contact_number = contact_number
        self._room_number = room_number
        self._move_in_date = move_in_date
        self._payment_status = payment_status
        self._archived_on = None  # used by Archivable

    # Properties
    @property
    def tenant_id(self):
        """The tenant's unique id."""
        return self._tenant_id

    @property
    def name(self):
        """The tenant's full name."""
        return self._name

    @name.setter
    def name(self, value):
        """Change the name; rejects an empty value."""
        if not value or not value.strip():
            raise InvalidInputError("Name cannot be empty.")
        self._name = value.strip()

    @property
    def contact_number(self):
        """The tenant's phone number."""
        return self._contact_number

    @property
    def room_number(self):
        """The room the tenant lives in."""
        return self._room_number

    @property
    def move_in_date(self):
        """Move-in date as text, YYYY-MM-DD."""
        return self._move_in_date

    @property
    def payment_status(self):
        """'Paid' or 'Unpaid'."""
        return self._payment_status

    def mark_paid(self):
        """Set the payment status to Paid."""
        self._payment_status = "Paid"

    def mark_unpaid(self):
        """Set the payment status back to Unpaid (a new month started)."""
        self._payment_status = "Unpaid"

    # Polymorphism: every subclass must implement this
    @abstractmethod
    def compute_monthly_bill(self, base_rate: float) -> float:
        """Return this tenant's monthly bill from the room's base rate."""
        pass

    def to_dict(self) -> dict:
        """Return the shared fields as a dict; subclasses add their own fields."""
        return {
            "tenant_id": self._tenant_id,
            "name": self._name,
            "contact_number": self._contact_number,
            "room_number": self._room_number,
            "move_in_date": self._move_in_date,
            "payment_status": self._payment_status,
            "tenant_type": self.__class__.__name__,
            "archived_on": self._archived_on,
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
            tenant = RegularTenant(*common, float(data.get("deposit", 0)))
        elif kind == "StudentTenant":
            tenant = StudentTenant(*common, data.get("school", ""),
                                   float(data.get("discount_rate", 0)))
        elif kind == "BedspaceTenant":
            tenant = BedspaceTenant(*common, int(data.get("bed_number", 1)))
        else:
            raise InvalidInputError(f"Unknown tenant type: {kind}")
        tenant._archived_on = data.get("archived_on")
        return tenant


class RegularTenant(Tenant):
    """A tenant who rents the room at full price and pays a deposit."""
    def __init__(self, tenant_id, name, contact_number, room_number,
                 move_in_date, payment_status, deposit):
        """Create a regular tenant with a deposit amount."""
        super().__init__(tenant_id, name, contact_number, room_number,
                         move_in_date, payment_status)
        self._deposit = deposit

    def compute_monthly_bill(self, base_rate: float) -> float:
        """Regular tenants pay the full room rate."""
        return base_rate

    def to_dict(self) -> dict:
        """Add the deposit to the saved fields."""
        data = super().to_dict()
        data["deposit"] = self._deposit
        return data


class StudentTenant(Tenant):
    """A student tenant who gets a discount on the room rate."""
    def __init__(self, tenant_id, name, contact_number, room_number,
                 move_in_date, payment_status, school, discount_rate):
        """Create a student tenant; discount_rate must be between 0 and 1."""
        super().__init__(tenant_id, name, contact_number, room_number,
                         move_in_date, payment_status)
        if not 0 <= discount_rate <= 1:
            raise InvalidInputError("Discount rate must be between 0 and 1.")
        self._school = school
        self._discount_rate = discount_rate

    def compute_monthly_bill(self, base_rate: float) -> float:
        """Students pay the room rate minus their discount."""
        return base_rate * (1 - self._discount_rate)

    def to_dict(self) -> dict:
        """Add the school and discount rate to the saved fields."""
        data = super().to_dict()
        data["school"] = self._school
        data["discount_rate"] = self._discount_rate
        return data


class BedspaceTenant(Tenant):
    """A tenant who rents one bed in a shared room."""
    BEDS_PER_ROOM = 4  # assumption: a bedspace is a quarter of the room rate

    def __init__(self, tenant_id, name, contact_number, room_number,
                 move_in_date, payment_status, bed_number):
        """Create a bedspace tenant with their bed number."""
        super().__init__(tenant_id, name, contact_number, room_number,
                         move_in_date, payment_status)
        self._bed_number = bed_number

    def compute_monthly_bill(self, base_rate: float) -> float:
        """Bedspace tenants pay the room rate divided by BEDS_PER_ROOM."""
        return base_rate / self.BEDS_PER_ROOM

    def to_dict(self) -> dict:
        """Add the bed number to the saved fields."""
        data = super().to_dict()
        data["bed_number"] = self._bed_number
        return data


# ---------------------------------------------------------------- Room
class Room:
    """A room with a capacity (max tenants) and a monthly rate."""
    def __init__(self, room_number, capacity, monthly_rate):
        """Create a room; capacity must be at least 1 and the rate 0 or more."""
        if capacity < 1:
            raise InvalidInputError("Capacity must be at least 1.")
        if not math.isfinite(monthly_rate) or monthly_rate < 0:
            raise InvalidInputError("Monthly rate must be a valid number, 0 or more.")
        self._room_number = room_number
        self._capacity = capacity
        self._monthly_rate = monthly_rate

    @property
    def room_number(self):
        """The room's number, e.g. '101'."""
        return self._room_number

    @property
    def capacity(self):
        """The maximum number of tenants."""
        return self._capacity

    @property
    def monthly_rate(self):
        """The base monthly rent for the room."""
        return self._monthly_rate

    def to_dict(self) -> dict:
        """Return the room as a dict for saving to JSON."""
        return {
            "room_number": self._room_number,
            "capacity": self._capacity,
            "monthly_rate": self._monthly_rate,
        }

    @staticmethod
    def from_dict(data: dict) -> "Room":
        """Build a Room from a saved JSON dict."""
        return Room(data["room_number"], int(data["capacity"]),
                    float(data["monthly_rate"]))


# --------------------------------------------------- MaintenanceRequest
class MaintenanceRequest(Archivable):
    """A repair request sent by a tenant to the owner."""
    STATUSES = ("Pending", "In Progress", "Resolved")

    def __init__(self, request_id, tenant_id, category, description,
                 date_reported=None, status="Pending", admin_note="",
                 archived_on=None):
        """Create a request; the date defaults to today."""
        self._request_id = request_id
        self._tenant_id = tenant_id
        self._category = category
        self._description = description
        self._date_reported = date_reported or date.today().isoformat()
        self._status = status
        self._admin_note = admin_note
        self._archived_on = archived_on  # used by Archivable

    @property
    def request_id(self):
        """The request's unique id."""
        return self._request_id

    @property
    def tenant_id(self):
        """The id of the tenant who sent it."""
        return self._tenant_id

    @property
    def status(self):
        """'Pending', 'In Progress' or 'Resolved'."""
        return self._status

    @status.setter
    def status(self, value):
        """Change the status; rejects values not in STATUSES."""
        if value not in self.STATUSES:
            raise InvalidInputError(f"Status must be one of {self.STATUSES}.")
        self._status = value

    @property
    def admin_note(self):
        """The owner's note to the tenant."""
        return self._admin_note

    @admin_note.setter
    def admin_note(self, value):
        """Change the owner's note."""
        self._admin_note = value

    def to_dict(self) -> dict:
        """Return the request as a dict for saving to JSON."""
        return {
            "request_id": self._request_id,
            "tenant_id": self._tenant_id,
            "category": self._category,
            "description": self._description,
            "date_reported": self._date_reported,
            "status": self._status,
            "admin_note": self._admin_note,
            "archived_on": self._archived_on,
        }

    @staticmethod
    def from_dict(data: dict) -> "MaintenanceRequest":
        """Build a MaintenanceRequest from a saved JSON dict."""
        return MaintenanceRequest(
            data["request_id"], data["tenant_id"], data["category"],
            data["description"], data.get("date_reported"),
            data.get("status", "Pending"), data.get("admin_note", ""),
            data.get("archived_on"),
        )


# -------------------------------------------------------- Announcement
class Announcement:
    """A notice the owner posts for all tenants."""
    def __init__(self, announcement_id, title, message, date_posted=None):
        """Create an announcement; title and message are required."""
        if not title or not message:
            raise InvalidInputError("Title and message are required.")
        self._announcement_id = announcement_id
        self._title = title
        self._message = message
        self._date_posted = date_posted or date.today().isoformat()

    @property
    def announcement_id(self):
        """The announcement's unique id."""
        return self._announcement_id

    def to_dict(self) -> dict:
        """Return the announcement as a dict for saving to JSON."""
        return {
            "announcement_id": self._announcement_id,
            "title": self._title,
            "message": self._message,
            "date_posted": self._date_posted,
        }

    @staticmethod
    def from_dict(data: dict) -> "Announcement":
        """Build an Announcement from a saved JSON dict."""
        return Announcement(data["announcement_id"], data["title"],
                            data["message"], data.get("date_posted"))

# ------------------------------------------------------------- Profile
class Profile:
    """A tenant's own profile: photo, home address and emergency contact.

    Filled in by the tenant on their first login so the owner can recognise
    them. Linked to a Tenant by tenant_id (one profile per tenant).
    """

    def __init__(self, tenant_id, home_address, emergency_name,
                 emergency_number, photo=None, updated_on=None):
        """Create a profile; address and emergency contact are required."""
        if not (home_address or "").strip():
            raise InvalidInputError("Home address is required.")
        if not (emergency_name or "").strip():
            raise InvalidInputError("Emergency contact name is required.")
        digits = "".join(ch for ch in (emergency_number or "") if ch.isdigit())
        if not 7 <= len(digits) <= 15:
            raise InvalidInputError("Emergency contact number must have 7 to 15 digits.")
        self._tenant_id = tenant_id
        self._home_address = home_address.strip()
        self._emergency_name = emergency_name.strip()
        self._emergency_number = emergency_number.strip()
        self._photo = photo  # file name inside static/uploads/profiles, or None
        self._updated_on = updated_on or date.today().isoformat()

    @property
    def tenant_id(self):
        """The id of the tenant this profile belongs to."""
        return self._tenant_id

    @property
    def home_address(self):
        """The tenant's permanent home address."""
        return self._home_address

    @property
    def emergency_name(self):
        """Who to contact in an emergency."""
        return self._emergency_name

    @property
    def emergency_number(self):
        """The emergency contact's phone number."""
        return self._emergency_number

    @property
    def photo(self):
        """File name of the profile photo, or None if there is none."""
        return self._photo

    @property
    def updated_on(self):
        """Date the profile was last saved ('YYYY-MM-DD')."""
        return self._updated_on

    def to_dict(self) -> dict:
        """Return the profile as a dict for saving to JSON."""
        return {
            "tenant_id": self._tenant_id,
            "home_address": self._home_address,
            "emergency_name": self._emergency_name,
            "emergency_number": self._emergency_number,
            "photo": self._photo,
            "updated_on": self._updated_on,
        }

    @staticmethod
    def from_dict(data: dict) -> "Profile":
        """Build a Profile from a saved JSON dict."""
        return Profile(data["tenant_id"], data["home_address"],
                       data["emergency_name"], data["emergency_number"],
                       data.get("photo"), data.get("updated_on"))


# ------------------------------------------------------------- Payment
class Payment:
    """One month's rent paid by a tenant. Kept as a history (never edited)."""

    def __init__(self, payment_id, tenant_id, month, amount, paid_on=None):
        """Create a payment record; month is 'YYYY-MM' and amount must be 0 or more."""
        try:
            date.fromisoformat(f"{month}-01")
        except (TypeError, ValueError):
            raise InvalidInputError("Payment month must look like 2026-12.")
        if amount < 0:
            raise InvalidInputError("Payment amount cannot be negative.")
        self._payment_id = payment_id
        self._tenant_id = tenant_id
        self._month = month
        self._amount = amount
        self._paid_on = paid_on or date.today().isoformat()

    @property
    def payment_id(self):
        """The payment's unique id."""
        return self._payment_id

    @property
    def tenant_id(self):
        """The id of the tenant who paid."""
        return self._tenant_id

    @property
    def month(self):
        """The month this payment is for, 'YYYY-MM'."""
        return self._month

    @property
    def amount(self):
        """How much was paid (the tenant's bill at that time)."""
        return self._amount

    @property
    def paid_on(self):
        """The date it was marked as paid, 'YYYY-MM-DD'."""
        return self._paid_on

    def to_dict(self) -> dict:
        """Return the payment as a dict for saving to JSON."""
        return {"payment_id": self._payment_id, "tenant_id": self._tenant_id,
                "month": self._month, "amount": self._amount, "paid_on": self._paid_on}

    @staticmethod
    def from_dict(data: dict) -> "Payment":
        """Build a Payment from a saved JSON dict."""
        return Payment(data["payment_id"], data["tenant_id"], data["month"],
                       float(data["amount"]), data.get("paid_on"))
