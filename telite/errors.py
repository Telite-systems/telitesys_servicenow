"""Errors that carry a message safe to show to the person using the app."""


class DomainError(Exception):
    status = 422

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


class NotFound(DomainError):
    status = 404

    def __init__(self, message="We could not find that record."):
        super().__init__(message)


class Forbidden(DomainError):
    status = 403

    def __init__(self, message="You do not have permission to do that."):
        super().__init__(message)


class Conflict(DomainError):
    """Someone else changed the record, or the record is not in the right state."""

    status = 409
