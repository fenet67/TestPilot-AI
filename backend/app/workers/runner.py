"""Runs one stored run job through the same agent loop the HTTP route uses.

The worker holds no special power: it calls :meth:`AgentLoopService.run`, which
still composes the same planner and the same ``SessionRunService`` checks as the
synchronous ``/run`` endpoint. The runner only records how the call ended on the
job row and releases the browser afterwards.

The services are arguments, so tests drive this function with a fake loop and
prove the success, failure and cleanup paths without Redis or Chromium.
"""

from uuid import UUID

from app.browser.engine import BrowserEngine
from app.schemas.jobs import RunJobResponse
from app.services.agent_loop import AgentLoopService
from app.services.jobs import RunJobService
from app.services.runs import SessionRunService


async def execute(
    job_id: UUID,
    *,
    jobs: RunJobService,
    loop: AgentLoopService,
    runs: SessionRunService,
    engine: BrowserEngine,
) -> RunJobResponse:
    """Run the queued job and store its outcome on the row.

    Any exception from the loop is recorded on the job (capped to a short message)
    and returned as a ``failed`` job. The episode and the browser are released in a
    ``finally`` block, so a failed job cannot leak a Chromium process.
    """
    job = jobs.get_job(job_id)
    jobs.mark_running(job_id)
    try:
        response = await loop.run(job.session_id, max_iterations=job.max_iterations)
    except Exception as exc:
        message = str(exc).strip() or type(exc).__name__
        return jobs.mark_failed(job_id, message)
    else:
        return jobs.mark_succeeded(job_id, response)
    finally:
        await runs.close_all()
        await engine.stop()
