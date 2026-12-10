"""Background worker loop for the search planning stage (PLAN-4, PLAN-5)."""

from __future__ import annotations

import asyncio
import logging
import signal
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from common.config import settings
from common.db.models import TopicModel
from common.db.session import async_session_factory, close_db
from common.inference.client import InferenceClient
from common.schemas.topic import SearchPlan, TaskStage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)


class SearchPlanGenerator(Protocol):
    """Protocol for search plan generation agents consumed by the worker."""

    async def generate(
        self,
        *,
        topic_id: UUID,
        query: str,
        languages: list[str] | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        publication_types: list[str] | None = None,
    ) -> SearchPlan: ...


@dataclass(frozen=True, slots=True)
class _PlanningTopicSnapshot:
    topic_id: UUID
    query: str
    languages: list[str] | None
    year_from: int | None
    year_to: int | None
    publication_types: list[str] | None


async def process_next_planning_topic(
    session_factory: async_sessionmaker[AsyncSession],
    planner_agent: SearchPlanGenerator,
) -> bool:
    """Claim and process the oldest topic in ``planning`` stage.

    Uses two short DB transactions (read snapshot, then write result) so that no
    database session or row lock is held while waiting on the LLM call.

    Returns ``True`` if a topic was picked up (whether generation succeeded,
    failed, or was skipped due to a concurrent stage change), or ``False`` if no
    ``planning`` topics were waiting.
    """
    snapshot: _PlanningTopicSnapshot | None = None

    async with session_factory() as session:
        stmt = (
            select(TopicModel)
            .where(TopicModel.stage == TaskStage.PLANNING.value)
            .order_by(TopicModel.created_at.asc())
            .limit(1)
        )
        result = await session.execute(stmt)
        topic = result.scalar_one_or_none()
        if topic is None:
            return False

        snapshot = _PlanningTopicSnapshot(
            topic_id=topic.id,
            query=topic.query,
            languages=list(topic.languages) if topic.languages is not None else None,
            year_from=topic.year_from,
            year_to=topic.year_to,
            publication_types=(
                list(topic.publication_types) if topic.publication_types is not None else None
            ),
        )

    plan: SearchPlan | None = None
    error_msg: str | None = None
    try:
        plan = await planner_agent.generate(
            topic_id=snapshot.topic_id,
            query=snapshot.query,
            languages=snapshot.languages,
            year_from=snapshot.year_from,
            year_to=snapshot.year_to,
            publication_types=snapshot.publication_types,
        )
    except Exception as exc:
        logger.exception("Search plan generation failed for topic %s", snapshot.topic_id)
        error_msg = str(exc) or exc.__class__.__name__

    async with session_factory() as session:
        topic = await session.get(TopicModel, snapshot.topic_id)
        if topic is None or topic.stage != TaskStage.PLANNING.value:
            logger.info(
                "Skipping plan persistence for topic %s: stage is %s",
                snapshot.topic_id,
                topic.stage if topic is not None else "<deleted>",
            )
            return True

        if plan is not None:
            topic.search_plan = plan.model_dump(mode="json")
            topic.stage = TaskStage.AWAITING_PLAN_APPROVAL.value
        else:
            failed_plan = SearchPlan(
                topic_id=snapshot.topic_id,
                sub_questions=[],
                approved=False,
                error=error_msg,
            )
            topic.search_plan = failed_plan.model_dump(mode="json")
            topic.stage = TaskStage.FAILED.value

        await session.commit()

    return True


async def _wait_poll_interval(interval: float, stop_event: asyncio.Event | None) -> None:
    if stop_event is None:
        await asyncio.sleep(interval)
        return
    if stop_event.is_set():
        return
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=interval)
    except TimeoutError:
        pass


async def run_worker_loop(
    session_factory: async_sessionmaker[AsyncSession],
    planner_agent: SearchPlanGenerator,
    *,
    poll_interval: float | None = None,
    stop_event: asyncio.Event | None = None,
) -> None:
    """Continuously poll for ``planning`` topics until stopped or cancelled."""
    interval = (
        settings.orchestrator_poll_interval_seconds
        if poll_interval is None
        else max(0.0, poll_interval)
    )

    while stop_event is None or not stop_event.is_set():
        try:
            processed = await process_next_planning_topic(session_factory, planner_agent)
        except asyncio.CancelledError:
            logger.info("Orchestrator worker loop cancelled; shutting down")
            return
        except Exception:
            logger.exception("Unexpected error in orchestrator worker loop")
            processed = False

        if not processed:
            try:
                await _wait_poll_interval(interval, stop_event)
            except asyncio.CancelledError:
                logger.info("Orchestrator worker loop cancelled during sleep; shutting down")
                return


async def main() -> None:
    """Entrypoint for the orchestrator background worker process."""
    from orchestrator.planning.agent import SearchPlanAgent

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def _request_stop(_signum: int, _frame: object) -> None:
        if not loop.is_closed():
            loop.call_soon_threadsafe(stop_event.set)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, _request_stop)

    async with InferenceClient() as inference_client:
        planner_agent = SearchPlanAgent(inference_client)
        logger.info("Starting orchestrator planning worker")
        try:
            await run_worker_loop(
                async_session_factory,
                planner_agent,
                stop_event=stop_event,
            )
        finally:
            await close_db()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    asyncio.run(main())
