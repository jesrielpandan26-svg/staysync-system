class BoardingHouseError(Exception):
    """Base exception for all StaySync errors."""
    pass

class DuplicateTenantError(BoardingHouseError): pass
class TenantNotFoundError(BoardingHouseError): pass
class RoomFullError(BoardingHouseError): pass
class InvalidInputError(BoardingHouseError): pass
class AuthenticationError(BoardingHouseError): pass
class PermissionDeniedError(BoardingHouseError): pass