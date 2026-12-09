"""Session run service — the deterministic shell around a live browser page.

Days 1–6 could validate a URL and perform one isolated action. A *run* is what the
agent actually needs: one page that stays open, a history of steps, and hard budgets
the model cannot talk its way past.

This service owns that shell and nothing else. It does not decide *which* action to
take — on Day 8 the model does, by calling these same methods through tools. Keeping
the decision out of here is why the loop can later change its mind (or its model)
without touching step storage or limit enforcement.

Deterministic guardrails, all enforced here rather than in a prompt:

* ``max_steps`` — the step count comes from the database, not from a counter in
  memory, so it stays correct for a run that spans requests.
* ``max_duration_seconds`` — measured from the run's first step to now.
* One live episode per session, and one step at a time per session (a per-session
  lock), so two requests cannot interleave writes into the same history.
* A failed action is still recorded, with its error and whatever the page could
  still be read as. Evidence of a failure is evidence.

The registry of open episodes is process-local. That is honest for now: one uvicorn
worker owns a session it started, and a restart closes the browser. Day 20's job
queue is where runs get resumable across processes.
"""

import asyncio
import contextlib
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import HttpUrl
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.browser.engine import BrowserEngine, BrowserEpisode, get_browser_engine
from app.core.exceptions import (
    RunDeadlineExceededError,
    SessionAlreadyRunningError,
    SessionNotRunningError,
    StepBudgetExhaustedError,
)
from app.db.session import SessionFactory
from app.models.step import SessionStep
from app.schemas.actions import BrowserAction
from app.schemas.observation import PageObservation
from app.schemas.session import SessionResponse, SessionStatus
from app.schemas.steps import SessionStepResponse
from app.services.sessions import SessionService, _as_utc, get_session_service

MAX_ERROR_LENGTH = 500


@dataclass(frozen=True)
class RunBudget:
    """The run's remaining step and wall-clock budgets, read at one moment.

    Exposed so the agent loop can decide *before* asking the model whether another
    step is even possible. The authoritative enforcement still happens in
    :meth:`SessionRunService.perform`, which checks the same values again.
    """

    steps_used: int
    max_steps: int
    elapsed_seconds: float
    max_duration_seconds: int

    @property
    def steps_remaining(self) -> int:
        return max(0, self.max_steps - self.steps_used)

    @property
    def steps_exhausted(self) -> bool:
        return self.steps_used >= self.max_steps

    @property
    def deadline_exceeded(self) -> bool:
        return self.elapsed_seconds > self.max_duration_seconds


class SessionRunService:
    """Starts, steps and finishes a session against one live page."""

    def __init__(
        self,
        *,
        session_service: SessionService,
        session_factory: sessionmaker[Session],
        engine: BrowserEngine,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = session_service
        self._session_factory = session_factory
        self._engine = engine
        self._now = now or (lambda: datetime.now(UTC))
        self._episodes: dict[UUID, BrowserEpisode] = {}
        self._locks: defaultdict[UUID, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def start(self, session_id: UUID) -> tuple[SessionResponse, SessionStepResponse]:
        """Open the session's target and record the run's first observation.

        The target is validated again by the engine before Chromium starts, even
        though it was validated at session creation: a stored URL is still input, and
        the policy may have changed since it was written.
        """
        session = self._sessions.get_session(session_id)

        async with self._lock_for(session_id):
            if session_id in self._episodes or session.status != SessionStatus.CREATED:
                raise SessionAlreadyRunningError(session_id, session.status)

            episode = await self._engine.open_episode(HttpUrl(session.url))
            try:
                observation = await episode.observe()
                step = self._record(
                    session_id,
                    index=0,
                    action="observe",
                    target=None,
                    value_length=None,
                    duration_ms=observation.duration_ms,
                    observation=observation,
                    error=None,
                )
                running = self._sessions.set_status(session_id, SessionStatus.RUNNING)
            except BaseException:
                # A run that could not start must not keep a browser context alive.
                await episode.close()
                raise

        self._episodes[session_id] = episode
        return running, step

    async def perform(
        self,
        session_id: UUID,
        action: BrowserAction,
        *,
        case_id: UUID | None = None,
    ) -> SessionStepResponse:
        """Perform one validated action and append it to the session's history.

        Budgets are checked *before* anything happens to the page, so a refused step
        costs no browser work and leaves the history untouched. ``case_id`` is written
        onto the step so a planned case's evidence can be selected later; the loop
        passes it, and a manually stepped run simply leaves it null.
        """
        self._sessions.get_session(session_id)

        async with self._lock_for(session_id):
            session = self._sessions.get_session(session_id)
            episode = self._episodes.get(session_id)
            if episode is None or session.status != SessionStatus.RUNNING:
                raise SessionNotRunningError(session_id)

            budget = self.budget(session_id)
            if budget.steps_exhausted:
                raise StepBudgetExhaustedError(session_id, budget.max_steps)
            if budget.deadline_exceeded:
                raise RunDeadlineExceededError(
                    session_id, budget.max_duration_seconds
                )
            used = budget.steps_used

            try:
                result = await episode.perform(action)
            except Exception as exc:
                # The action failed, but the page is evidence too. Record what can
                # still be read, then let the domain error keep its own status code.
                observation = await self._safe_observe(episode)
                self._record(
                    session_id,
                    index=used,
                    action=action.type,
                    target=action.target,
                    value_length=None,
                    duration_ms=0,
                    observation=observation,
                    error=str(exc)[:MAX_ERROR_LENGTH],
                    case_id=case_id,
                )
                raise

            return self._record(
                session_id,
                index=used,
                action=result.action,
                target=result.target,
                value_length=result.value_length,
                duration_ms=result.duration_ms,
                observation=result.observation,
                error=None,
                case_id=case_id,
            )

    def budget(self, session_id: UUID) -> RunBudget:
        """Read the run's remaining budgets from persisted state.

        The step count and start time come from ``session_steps``, so the answer is
        the same across requests and cannot drift from the history it describes.
        """
        session = self._sessions.get_session(session_id)
        started_at = self._run_started_at(session_id)
        elapsed = (
            0.0 if started_at is None else (self._now() - started_at).total_seconds()
        )
        return RunBudget(
            steps_used=self._step_count(session_id),
            max_steps=session.limits.max_steps,
            elapsed_seconds=elapsed,
            max_duration_seconds=session.limits.max_duration_seconds,
        )

    def list_steps(self, session_id: UUID) -> list[SessionStepResponse]:
        """The session's history, oldest first."""
        self._sessions.get_session(session_id)
        with self._session_factory() as db:
            records = db.scalars(
                select(SessionStep)
                .where(SessionStep.session_id == session_id)
                .order_by(SessionStep.step_index)
            ).all()
            return [_to_response(record) for record in records]

    async def finish(self, session_id: UUID, status: SessionStatus) -> SessionResponse:
        """Close the live page and move the session to a terminal status."""
        self._sessions.get_session(session_id)

        async with self._lock_for(session_id):
            episode = self._episodes.pop(session_id, None)
            if episode is not None:
                await episode.close()
            return self._sessions.set_status(session_id, status)

    async def close_all(self) -> None:
        """Close every open episode. Called from the app's shutdown hook."""
        episodes, self._episodes = self._episodes, {}
        for episode in episodes.values():
            with contextlib.suppress(Exception):
                await episode.close()

    def _lock_for(self, session_id: UUID) -> asyncio.Lock:
        return self._locks[session_id]

    async def _safe_observe(self, episode: BrowserEpisode) -> PageObservation | None:
        """Read the page if it still can be read; ``None`` when it cannot."""
        try:
            return await episode.observe()
        except Exception:
            return None

    def _step_count(self, session_id: UUID) -> int:
        with self._session_factory() as db:
            count = db.scalar(
                select(func.count()).select_from(SessionStep).where(
                    SessionStep.session_id == session_id
                )
            )
            return int(count or 0)

    def _run_started_at(self, session_id: UUID) -> datetime | None:
        with self._session_factory() as db:
            started = db.scalar(
                select(func.min(SessionStep.created_at)).where(
                    SessionStep.session_id == session_id
                )
            )
        return None if started is None else _as_utc(started)

    def _record(
        self,
        session_id: UUID,
        *,
        index: int,
        action: str,
        target: str | None,
        value_length: int | None,
        duration_ms: int,
        observation: PageObservation | None,
        error: str | None,
        case_id: UUID | None = None,
    ) -> SessionStepResponse:
        """Persist one step and return it in the API shape."""
        record = SessionStep(
            id=uuid4(),
            session_id=session_id,
            step_index=index,
            action=action,
            target=target,
            value_length=value_length,
            duration_ms=duration_ms,
            observation=(
                None if observation is None else observation.model_dump(mode="json")
            ),
            error=error,
            case_id=case_id,
            created_at=self._now(),
        )
        with self._session_factory.begin() as db:
            db.add(record)
        return _to_response(record)


_service = SessionRunService(
    session_service=get_session_service(),
    session_factory=SessionFactory,
    engine=get_browser_engine(),
)


def get_run_service() -> SessionRunService:
    """FastAPI dependency, overridable in tests."""
    return _service


def _to_response(record: SessionStep) -> SessionStepResponse:
    return SessionStepResponse(
        index=record.step_index,
        action=record.action,
        target=record.target,
        value_length=record.value_length,
        duration_ms=record.duration_ms,
        observation=(
            None
            if record.observation is None
            else PageObservation.model_validate(record.observation)
        ),
        error=record.error,
        case_id=record.case_id,
        created_at=_as_utc(record.created_at),
    )
