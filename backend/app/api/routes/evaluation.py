"""Evaluation endpoint (Day 19).

One thin route over ``EvaluationService``: read every session's latest stored plan,
its verdicts, analyses and bug reports, and return outcome totals plus the four
consistency checks. Nothing is executed, no page is touched and no model is called.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.schemas.evaluation import EvaluationSummary
from app.services.evaluation import EvaluationService, get_evaluation_service

router = APIRouter(prefix="/evaluation", tags=["evaluation"])

EvaluationDep = Annotated[EvaluationService, Depends(get_evaluation_service)]


@router.get(
    "",
    response_model=EvaluationSummary,
    summary="Evaluate the stored results",
    description=(
        "Computes outcome totals and four consistency checks over every session's "
        "latest stored plan, case verdicts, steps and bug reports. Reads stored rows "
        "only: no model is called and no page is touched."
    ),
)
def get_evaluation(service: EvaluationDep) -> EvaluationSummary:
    return service.evaluate()
