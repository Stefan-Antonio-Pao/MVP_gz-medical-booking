class MedicalBookingError(Exception):
    """Base class for expected application errors."""

    status_code = 400

    def __init__(self, message, status_code=None, field_errors=None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code or self.status_code
        self.field_errors = field_errors or {}


class ConfigurationError(MedicalBookingError):
    status_code = 500


class ValidationError(MedicalBookingError):
    status_code = 400


class AuthenticationError(MedicalBookingError):
    status_code = 401


class AuthorizationError(MedicalBookingError):
    status_code = 403


class NotFoundError(MedicalBookingError):
    status_code = 404


class ConflictError(MedicalBookingError):
    status_code = 409


class BusyError(MedicalBookingError):
    status_code = 503


class IdempotencyConflictError(ConflictError):
    """A reused request token contains different booking data."""


class SlotUnavailableError(ConflictError):
    """The selected slot is no longer available."""
