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


class SessionStateError(AppError):
    """The session is not in a state that allows the requested operation.

    409 rather than 400: the request is well-formed, but it conflicts with the
    session's current lifecycle state.
    """

    status_code = 409


class SessionNotRunningError(SessionStateError):
    """A step was requested for a session with no live page."""

    def __init__(self, session_id: UUID) -> None:
        super().__init__(
            f"Session '{session_id}' is not running; start it before sending steps."
        )


class SessionAlreadyRunningError(SessionStateError):
    """A run was started for a session that is already running or finished."""

    def __init__(self, session_id: UUID, status: str) -> None:
        super().__init__(f"Session '{session_id}' is already '{status}' and cannot be started.")


class StepBudgetExhaustedError(SessionStateError):
    """The session has used every step its ``max_steps`` limit allows."""

    def __init__(self, session_id: UUID, max_steps: int) -> None:
        super().__init__(
            f"Session '{session_id}' reached its limit of {max_steps} steps; finish the run."
        )


class PlanNotFoundError(AppError):
    """The session has no stored plan yet.

    404 rather than 409: there is no plan to return or evaluate, and asking again
    without planning first will not help.
    """

    status_code = 404

    def __init__(self, session_id: UUID) -> None:
        super().__init__(
            f"Session '{session_id}' has no test plan; create one with POST /plan first."
        )


class DuplicateKnowledgeNoteError(AppError):
    """A knowledge note with the same title is already stored."""

    status_code = 409

    def __init__(self, title: str) -> None:
        super().__init__(f"A knowledge note titled '{title}' already exists.")


class LLMNotConfiguredError(AppError):
    """No model API key is configured, so no decision can be requested.

    503 rather than 500: the service is correct but cannot act until an operator
    sets ``OPENAI_API_KEY``. Saying so is more useful than a generic failure.
    """

    status_code = 503


class LLMRequestFailedError(AppError):
    """The model provider could not be reached, or returned nothing usable.

    502: the failure is upstream, not in the request the client sent.
    """

    status_code = 502


class InvalidModelOutputError(LLMRequestFailedError):
    """The model answered, but its structured output failed validation.

    A 502 for the same reason as any other model failure: the client asked a
    well-formed question and the upstream model produced something unusable.
    """


class InvalidModelDecisionError(InvalidModelOutputError):
    """The model answered, but its choice or arguments failed validation.

    Also a 502, and deliberately not a 400: the client asked a well-formed question;
    the model produced a bad answer. Nothing from that answer reaches the browser.
    """


class RunDeadlineExceededError(SessionStateError):
    """The session's wall-clock budget is spent."""

    def __init__(self, session_id: UUID, max_duration_seconds: int) -> None:
        super().__init__(
            f"Session '{session_id}' exceeded its {max_duration_seconds}-second budget; "
            "finish the run."
        )


class ActiveRunJobError(SessionStateError):
    """The session already has a queued or running run job."""

    def __init__(self, session_id: UUID) -> None:
        super().__init__(
            f"Session '{session_id}' already has a queued or running job; "
            "wait for it to finish before queueing another."
        )


class RunJobNotFoundError(AppError):
    """No run job exists with the requested id."""

    status_code = 404

    def __init__(self, job_id: UUID) -> None:
        super().__init__(f"Run job '{job_id}' was not found.")


class JobQueueUnavailableError(AppError):
    """The job broker could not accept the task.

    503: the service is correct, but the queue it depends on is not reachable.
    """

    status_code = 503

    def __init__(self) -> None:
        super().__init__(
            "The job queue is unavailable; check the Redis connection and try again."
        )
