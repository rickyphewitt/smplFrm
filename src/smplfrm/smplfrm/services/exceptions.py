"""Errors the services raise for a request that cannot be done.

Each error carries a stable ``code`` and a client-safe ``detail``; views
turn them into JSON:API error responses with the matching status. A
service subclasses one of the shared kinds below and sets its own code, so
callers can catch a kind (any ``NameTaken``) or one error.
"""


class ServiceError(Exception):
    """Base of every service error."""

    code = "service_error"
    detail = "The request could not be completed"

    def __init__(self, detail: str = None):
        if detail is not None:
            self.detail = detail
        super().__init__(self.detail)


class NameTaken(ServiceError):
    """Another record already uses the name."""

    code = "name_taken"
    detail = "This name is already used"


class InUse(ServiceError):
    """The record cannot be removed while something else uses it."""

    code = "in_use"
    detail = "This record is in use"


class NotFound(ServiceError):
    """No record matches."""

    code = "not_found"
    detail = "Not found"


class Invalid(ServiceError):
    """A value in the request is not allowed."""

    code = "invalid"
    detail = "The request is invalid"


class LimitExceeded(ServiceError):
    """Adding the record would pass a limit."""

    code = "limit_exceeded"
    detail = "A limit was reached"


class Conflict(ServiceError):
    """The request clashes with work that is already under way."""

    code = "conflict"
    detail = "The request conflicts with work already under way"
