"""Tests for the Day 14 failure analysis: code classifies, the model explains.

The plan, the verdicts and the explanations all come from one fake structured client,
so the whole flow — plan, one performed step, evaluate as failed, analyse — runs
through the real services and routes without a key, a network or a browser. The
classifier is a pure function of stored steps, so each of its three branches is
reachable by choosing the observation a fake page returns.
"""

import contextlib
import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.exceptions import ActionFailedError
from app.llm.failures import (
    FAILURE_INSTRUCTIONS,
    FAILURE_SCHEMA,
    FAILURE_SCHEMA_NAME,
)
from app.llm.plans import PLAN_SCHEMA_NAME
from app.main import app
from app.schemas.actions import ActionResult
from app.schemas.observation import ConsoleEntry, DomSnapshot, FailedRequest, PageObservation
from app.schemas.plans import PlannedCase
from app.schemas.steps import SessionStepResponse
from app.services.failures import (
    FailureService,
    get_failure_service,
    select_failure_evidence,
)
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service

SESSIONS_URL = f"{settings.API_PREFIX}/sessions"
TARGET = "https://example.com/shop"
OBJECTIVE = "A visitor can search for a product and see matching results"

PLAN = {
    "summary": "Verify that a search returns matching products.",
    "test_cases": [
        {
            "title": "Search returns matches",
            "goal": "Search the catalogue for a known product.",
            "expected_outcome": "The results list shows the matching product.",
            "priority": "high",
        }
    ],
}


def _observation(
    *,
    status: int = 200,
    console_errors: tuple[ConsoleEntry, ...] = (),
    failed_requests: tuple[FailedRequest, ...] = (),
) -> PageObservation:
    return PageObservation(
        requested_url=TARGET,
        final_url=TARGET,
        status=status,
        duration_ms=12,
        dom=DomSnapshot(
            title="Fixture shop",
            headings=["Fixture shop"],
            buttons=["Search"],
            links=[],
            inputs=['input[text] "Search products"'],
            text_excerpt="Fixture shop. Results: 2 products.",
        ),
        console_errors=list(console_errors),
        failed_requests=list(failed_requests),
    )


class FakeEpisode:
    """A page whose actions and evidence a test chooses."""

    def __init__(
        self,
        *,
        action_error: bool = False,
        status: int = 200,
        console_errors: tuple[ConsoleEntry, ...] = (),
        failed_requests: tuple[FailedRequest, ...] = (),
    ) -> None:
        self._action_error = action_error
        self._status = status
        self._console_errors = console_errors
        self._failed_requests = failed_requests

    def _page(self) -> PageObservation:
        return _observation(
            status=self._status,
            console_errors=self._console_errors,
            failed_requests=self._failed_requests,
        )

    async def observe(self) -> PageObservation:
        return self._page()

    async def perform(self, action) -> ActionResult:
        if self._action_error:
            raise ActionFailedError("No element matched the target.")
        return ActionResult(
            action=action.type,
            target=getattr(action, "target", None),
            value_length=None,
            duration_ms=5,
            observation=self._page(),
        )

    async def close(self) -> None:
        pass


class FakeEngine:
    def __init__(self, **episode_options: object) -> None:
        self._episode_options = episode_options

    async def open_episode(self, url) -> FakeEpisode:
        return FakeEpisode(**self._episode_options)  # type: ignore[arg-type]

    async def stop(self) -> None:
        pass


class FakeModels:
    """One model for all three structured calls, scripted per schema."""

    model = "fake-model"

    def __init__(
        self,
        *,
        verdict: str = "failed",
        citations: tuple[int, ...] = (1,),
        drop_explanation: bool = False,
    ) -> None:
        self.verdict = verdict
        self.citations = list(citations)
        self.drop_explanation = drop_explanation
        self.requests: list[dict[str, object]] = []

    async def generate_structured(
        self, *, instructions, content, schema, schema_name
    ) -> str:
        self.requests.append(
            {
                "instructions": instructions,
                "content": content,
                "schema": schema,
                "schema_name": schema_name,
            }
        )
        if schema_name == PLAN_SCHEMA_NAME:
            return json.dumps(PLAN)

        payload = json.loads(content)
        if schema_name == "test_case_evaluation":
            return json.dumps(
                {
                    "cases": [
                        {
                            "case_id": case["case_id"],
                            "status": self.verdict,
                            "evidence_step_indexes": self.citations,
                            "note": "The cited steps show what the page did.",
                        }
                        for case in payload["cases"]
                    ]
                }
            )
        assert schema_name == FAILURE_SCHEMA_NAME
        failures = payload["failures"]
        if self.drop_explanation:
            failures = failures[1:]
        return json.dumps(
            {
                "explanations": [
                    {
                        "case_id": failure["case_id"],
                        "explanation": (
                            "The cited steps show a failure that matches this class."
                        ),
                    }
                    for failure in failures
                ]
            }
        )


@pytest.fixture
def make_failure_client(
    session_factory,
) -> Iterator[Callable[..., tuple[TestClient, FakeModels]]]:
    with contextlib.ExitStack() as stack:

        def _make(
            *,
            verdict: str = "failed",
            citations: tuple[int, ...] = (1,),
            drop_explanation: bool = False,
            **episode_options: object,
        ) -> tuple[TestClient, FakeModels]:
            sessions = SessionService(session_factory)
            runs = SessionRunService(
                session_service=sessions,
                session_factory=session_factory,
                engine=FakeEngine(**episode_options),  # type: ignore[arg-type]
            )
            models = FakeModels(
                verdict=verdict,
                citations=citations,
                drop_explanation=drop_explanation,
            )
            plan_service = PlanService(
                session_service=sessions,
                run_service=runs,
                client=models,  # type: ignore[arg-type]
                session_factory=session_factory,
            )
            failure_service = FailureService(
                session_service=sessions,
                run_service=runs,
                plan_service=plan_service,
                client=models,  # type: ignore[arg-type]
                session_factory=session_factory,
            )
            app.dependency_overrides[get_session_service] = lambda: sessions
            app.dependency_overrides[get_run_service] = lambda: runs
            app.dependency_overrides[get_plan_service] = lambda: plan_service
            app.dependency_overrides[get_failure_service] = lambda: failure_service
            client = stack.enter_context(TestClient(app))
            return client, models

        yield _make

    app.dependency_overrides.clear()


def _started(client: TestClient) -> str:
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    assert created.status_code == 201
    session_id = created.json()["id"]
    assert client.post(f"{SESSIONS_URL}/{session_id}/start").status_code == 201
    return session_id


def _failed_case(client: TestClient, models: FakeModels) -> tuple[str, dict]:
    """Plan, take one step, then judge the case the way the test asks."""
    session_id = _started(client)
    planned = client.post(f"{SESSIONS_URL}/{session_id}/plan")
    assert planned.status_code == 200
    # A failed action is recorded as a step and answers 400; that is expected here.
    client.post(
        f"{SESSIONS_URL}/{session_id}/steps",
        json={"type": "click", "target": "text=Search"},
    )
    evaluated = client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate")
    assert evaluated.status_code == 200
    assert evaluated.json()["status"] == models.verdict
    return session_id, planned.json()


def _failures(client: TestClient, session_id: str):
    return client.post(f"{SESSIONS_URL}/{session_id}/plan/failures")


def test_a_console_error_failure_is_an_application_bug(make_failure_client) -> None:
    client, models = make_failure_client(
        console_errors=(ConsoleEntry(source="pageerror", text="TypeError: x is null"),)
    )
    session_id, plan = _failed_case(client, models)

    response = _failures(client, session_id)

    assert response.status_code == 200
    body = response.json()
    assert body["plan_id"] == plan["plan_id"]
    assert body["version"] == 1
    assert body["model"] == "fake-model"
    assert [failure["classification"] for failure in body["failures"]] == [
        "application_bug"
    ]
    assert body["failures"][0]["evidence_step_indexes"] == [1]
    assert "matches this class" in body["failures"][0]["explanation"]

    # The analysis is stored on the case, so reading the plan shows it too.
    stored = client.get(f"{SESSIONS_URL}/{session_id}/plan").json()
    case = stored["plan"]["test_cases"][0]
    assert case["failure_class"] == "application_bug"
    assert case["failure_explanation"] == body["failures"][0]["explanation"]
    assert case["failure_analyzed_at"] is not None


def test_a_server_error_is_an_application_bug_without_a_step_error(
    make_failure_client,
) -> None:
    client, models = make_failure_client(
        failed_requests=(
            FailedRequest(
                url="https://example.com/api/search",
                method="POST",
                status=500,
            ),
        )
    )
    session_id, _ = _failed_case(client, models)

    body = _failures(client, session_id).json()

    assert body["failures"][0]["classification"] == "application_bug"


def test_a_failed_action_is_an_automation_error(make_failure_client) -> None:
    client, models = make_failure_client(action_error=True)
    session_id, _ = _failed_case(client, models)

    body = _failures(client, session_id).json()

    assert body["failures"][0]["classification"] == "automation_error"


def test_a_clean_run_that_missed_the_outcome_is_a_test_assumption(
    make_failure_client,
) -> None:
    client, models = make_failure_client()
    session_id, _ = _failed_case(client, models)

    body = _failures(client, session_id).json()

    assert body["failures"][0]["classification"] == "test_assumption"


def test_the_model_receives_the_class_and_the_cited_steps(make_failure_client) -> None:
    client, models = make_failure_client(
        console_errors=(ConsoleEntry(source="console", text="Unhandled failure"),)
    )
    session_id, _ = _failed_case(client, models)

    _failures(client, session_id)

    request = models.requests[-1]
    assert request["schema_name"] == FAILURE_SCHEMA_NAME
    assert request["instructions"] == FAILURE_INSTRUCTIONS
    assert "untrusted" in request["instructions"]
    payload = json.loads(request["content"])
    failure = payload["failures"][0]
    assert failure["classification"] == "application_bug"
    assert [step["step"] for step in failure["steps"]] == [1]
    # The model gets no field in which to return a class or a verdict.
    assert set(request["schema"]["properties"]) == {"explanations"}
    properties = request["schema"]["properties"]["explanations"]["items"]["properties"]
    assert set(properties) == {"case_id", "explanation"}


def test_analysing_a_plan_without_a_failed_case_is_409_and_costs_no_call(
    make_failure_client,
) -> None:
    client, models = make_failure_client()
    session_id = _started(client)
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan").status_code == 200
    calls = len(models.requests)

    response = _failures(client, session_id)

    assert response.status_code == 409
    assert "no failed case" in response.json()["detail"].lower()
    assert len(models.requests) == calls


def test_analysing_without_a_plan_is_404(make_failure_client) -> None:
    client, _ = make_failure_client()
    session_id = _started(client)

    response = _failures(client, session_id)

    assert response.status_code == 404


def test_an_explanation_that_misses_a_case_is_a_502(make_failure_client) -> None:
    client, models = make_failure_client(
        drop_explanation=True,
        console_errors=(ConsoleEntry(source="console", text="Unhandled failure"),),
    )
    session_id, _ = _failed_case(client, models)

    response = _failures(client, session_id)

    assert response.status_code == 502
    stored = client.get(f"{SESSIONS_URL}/{session_id}/plan").json()
    assert stored["plan"]["test_cases"][0]["failure_class"] is None


def test_a_new_verdict_clears_the_old_failure_analysis(make_failure_client) -> None:
    client, models = make_failure_client(
        console_errors=(ConsoleEntry(source="console", text="Unhandled failure"),)
    )
    session_id, _ = _failed_case(client, models)
    assert _failures(client, session_id).status_code == 200

    models.verdict = "passed"
    models.citations = [1]
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate").status_code == 200

    case = client.get(f"{SESSIONS_URL}/{session_id}/plan").json()["plan"]["test_cases"][0]
    assert case["status"] == "passed"
    assert case["failure_class"] is None
    assert case["failure_explanation"] is None


def _stored_step(index: int, *, case_id: UUID | None = None) -> SessionStepResponse:
    """One stored step, stamped with the case it served when a test sets one."""
    return SessionStepResponse(
        index=index,
        action="click",
        target="text=Search",
        duration_ms=5,
        observation=_observation(),
        case_id=case_id,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_the_cap_keeps_every_cited_step_and_fills_the_rest_from_served() -> None:
    case = PlannedCase(
        case_id=uuid4(),
        position=0,
        title="Search returns matches",
        goal="Search the catalogue for a known product.",
        expected_outcome="The results list shows the matching product.",
        priority="high",
        status="failed",
        evidence_step_indexes=[8],
    )
    served = [_stored_step(index, case_id=case.case_id) for index in range(1, 7)]

    evidence = select_failure_evidence(case, [*served, _stored_step(8)])

    # The cited step is above the cap's sixth slot, so it must be kept first; the
    # remaining slots go to the steps the case served, in step order.
    assert [step.index for step in evidence] == [1, 2, 3, 4, 5, 8]


def test_a_citation_above_the_sixth_step_reaches_the_model(make_failure_client) -> None:
    cited = (1, 2, 3, 4, 5, 6, 7, 8)
    client, models = make_failure_client(
        citations=cited,
        console_errors=(ConsoleEntry(source="console", text="Unhandled failure"),),
    )
    session_id = _started(client)
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan").status_code == 200
    for _ in range(len(cited)):
        client.post(
            f"{SESSIONS_URL}/{session_id}/steps",
            json={"type": "click", "target": "text=Search"},
        )
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate").status_code == 200

    body = _failures(client, session_id).json()

    assert body["failures"][0]["evidence_step_indexes"] == list(cited)
    payload = json.loads(models.requests[-1]["content"])
    steps = payload["failures"][0]["steps"]
    assert [step["step"] for step in steps] == list(cited)


def test_the_failure_schema_is_strict_and_closed() -> None:
    _assert_closed(FAILURE_SCHEMA)


def _assert_closed(node: dict[str, object]) -> None:
    if node.get("type") == "object":
        assert node["additionalProperties"] is False
        properties = node["properties"]
        assert set(node["required"]) == set(properties)
        for child in properties.values():
            _assert_closed(child)
    if node.get("type") == "array":
        _assert_closed(node["items"])
