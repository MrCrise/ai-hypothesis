import asyncio
import logging
import re
import signal
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
from common.config import settings
from common.db.models import TopicModel
from common.db.session import async_session_factory, close_db
from common.inference import InferenceClient
from common.schemas.topic import SearchPlan, TaskStage
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from orchestrator.graphs.main_pipeline import (
    STAGES,
    TopicPipeline,
    Transition,
    build_pipeline_graph,
)

logger = logging.getLogger(__name__)
LEASE = timedelta(minutes=2)
_URL_RE = re.compile(r"https?://\S+")
_MAX_ERROR_DETAIL = 200


def format_execution_error(stage: str, exc: Exception) -> str:
    prefix = f"{stage}: {type(exc).__name__}"
    if isinstance(exc, httpx.HTTPStatusError):
        return f"{prefix}: HTTP {exc.response.status_code}"
    detail = " ".join(_URL_RE.sub("<url>", str(exc)).split())
    if not detail:
        return prefix
    if len(detail) > _MAX_ERROR_DETAIL:
        detail = detail[: _MAX_ERROR_DETAIL - 1].rstrip() + "…"
    return f"{prefix}: {detail}"


class TopicWorker:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], graph: Any) -> None:
        self.sessions = sessions
        self.graph = graph

    async def claim(self, owner: UUID) -> TopicModel | None:
        async with self.sessions.begin() as session:
            topic = await session.scalar(
                select(TopicModel)
                .where(
                    TopicModel.stage.in_(STAGES),
                    or_(TopicModel.lease_until.is_(None), TopicModel.lease_until <= func.now()),
                )
                .order_by(TopicModel.created_at, TopicModel.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if topic is None:
                return None
            now = (await session.execute(select(func.now()))).scalar_one()
            topic.lease_owner = owner
            topic.lease_until = now + LEASE
            await session.flush()
            session.expunge(topic)
            return topic

    async def heartbeat(self, topic_id: UUID, owner: UUID) -> None:
        while True:
            await asyncio.sleep(LEASE.total_seconds() / 3)
            try:
                async with self.sessions.begin() as session:
                    stmt = (
                        update(TopicModel)
                        .where(
                            TopicModel.id == topic_id,
                            TopicModel.lease_owner == owner,
                            TopicModel.lease_until > func.now(),
                        )
                        .values(lease_until=func.now() + LEASE)
                        .returning(TopicModel.id)
                    )
                    if await session.scalar(stmt) is None:
                        return
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning(
                    "Transient failure renewing lease for topic %s; retrying on next tick",
                    topic_id,
                    exc_info=True,
                )

    async def finish(
        self, snapshot: TopicModel, owner: UUID, transition: Transition, error: str | None = None
    ) -> bool:
        async with self.sessions.begin() as session:
            topic = await session.scalar(
                select(TopicModel)
                .where(
                    TopicModel.id == snapshot.id,
                    TopicModel.stage == snapshot.stage,
                    TopicModel.lease_owner == owner,
                    TopicModel.lease_until > func.now(),
                )
                .with_for_update()
            )
            if topic is None:
                return False
            if transition.persist:
                await transition.persist(session, topic)
            topic.stage = transition.stage
            topic.execution_data = transition.checkpoint
            topic.execution_error = error
            topic.lease_owner = None
            topic.lease_until = None
            return True

    async def run_once(self) -> bool:
        owner = uuid4()
        topic = await self.claim(owner)
        if topic is None:
            return False
        logger.info("Claimed topic %s (stage=%s)", topic.id, topic.stage)
        work = asyncio.create_task(self.graph.ainvoke({"topic": topic}))
        renew = asyncio.create_task(self.heartbeat(topic.id, owner))
        try:
            done, _ = await asyncio.wait((work, renew), return_when=asyncio.FIRST_COMPLETED)
            if renew in done:
                renew.result()
                return True
            result = work.result()
            transition: Transition = result["result"]
            logger.info("Topic %s: %s -> %s", topic.id, topic.stage, transition.stage)
            await self.finish(topic, owner, transition)
        except Exception as exc:
            logger.exception("Stage %s failed for topic %s", topic.stage, topic.id)
            formatted_error = format_execution_error(topic.stage, exc)
            persist_failed_plan = None
            if topic.stage == TaskStage.PLANNING.value:

                async def _save_failed_plan(session: AsyncSession, row: TopicModel) -> None:
                    row.search_plan = SearchPlan(
                        topic_id=row.id,
                        sub_questions=[],
                        approved=False,
                        error=formatted_error,
                    ).model_dump(mode="json")

                persist_failed_plan = _save_failed_plan

            await self.finish(
                topic,
                owner,
                Transition(
                    "failed",
                    {**(topic.execution_data or {}), "retry_stage": topic.stage},
                    persist_failed_plan,
                ),
                formatted_error,
            )
        finally:
            for task in (work, renew):
                task.cancel()
            await asyncio.gather(work, renew, return_exceptions=True)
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
    worker: TopicWorker,
    *,
    poll_interval: float | None = None,
    stop_event: asyncio.Event | None = None,
) -> None:
    """Continuously poll for pending topic stages until stopped or cancelled."""
    interval = (
        settings.orchestrator_poll_interval_seconds
        if poll_interval is None
        else max(0.0, poll_interval)
    )
    while stop_event is None or not stop_event.is_set():
        try:
            processed = await worker.run_once()
        except asyncio.CancelledError:
            logger.info("Orchestrator worker loop cancelled; shutting down")
            return
        except Exception:
            logger.exception("Topic queue unavailable")
            processed = False

        if not processed:
            try:
                await _wait_poll_interval(interval, stop_event)
            except asyncio.CancelledError:
                logger.info("Orchestrator worker loop cancelled during sleep; shutting down")
                return


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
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

    logger.info("Orchestrator worker started, polling PostgreSQL topic queue...")
    async with InferenceClient() as client:
        worker = TopicWorker(
            async_session_factory,
            build_pipeline_graph(TopicPipeline(async_session_factory, client)),
        )
        try:
            await run_worker_loop(worker, stop_event=stop_event)
        finally:
            await close_db()


if __name__ == "__main__":
    asyncio.run(main())
