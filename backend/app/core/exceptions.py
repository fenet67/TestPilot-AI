"""Domain exceptions.

These describe *expected* failures in business terms (a bad target, a missing
session) rather than as HTTP errors. Each one carries the status code the API
should answer with, so the handler in ``app/api/errors.py`` stays a single line.

Unexpected exceptions are deliberately not covered — those should surface as 500s
and be visible, not be disguised as normal API behaviour.
"""

from uuid import UUID


class AppError(Exception):
    """Base class for expected, user-facing application errors.

    Defaults to 400: "the request was understood but refused".
    """

    status_code: int = 400


class InvalidTargetError(AppError):
    """The target URL is well-formed but is not allowed by the security policy."""


class SessionNotFoundError(AppError):
    """No session exists with the requested id."""

    status_code = 404

    def __init__(self, session_id: UUID) -> None:
        super().__init__(f"Session '{session_id}' was not found.")


class NavigationTimeoutError(AppError):
    """The target accepted the request but did not finish loading in time."""

    status_code = 504


class NavigationFailedError(AppError):
    """The browser could not load the target (DNS, TLS, connection, crash)."""

    status_code = 502


class ActionTimeoutError(AppError):
    """The element never became actionable within the action's own timeout.

    A 504 rather than a 500: the site (or a slow third-party script) is the reason the
    action ran out of time, not a defect in this service.
    """

    status_code = 504


class ActionFailedError(AppError):
    """The action could not be performed on this page: no match, or not interactable.

    A 400 because the request asked for an element this page does not offer — the same
    class of mistake as an invalid target, and something the agent can retry with a
    different target rather than a reason to crash the run.
    """

    status_code = 400
