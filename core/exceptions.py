"""Custom exceptions for StaySync. All of them inherit from BoardingHouseError."""

class BoardingHouseError(Exception):
    """Base exception for all StaySync errors. Catch this to catch them all."""

class DuplicateTenantError(BoardingHouseError):
    """The same tenant (name + contact number) is already registered."""

class TenantNotFoundError(BoardingHouseError):
    """No tenant has the given id."""

class RoomFullError(BoardingHouseError):
    """The room already has as many tenants as its capacity."""

class InvalidInputError(BoardingHouseError):
    """A form value is missing or not valid."""

class AuthenticationError(BoardingHouseError):
    """Wrong username or password."""

class PermissionDeniedError(BoardingHouseError):
    """The user is not logged in, or has the wrong role for this page."""
