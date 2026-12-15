"""Vercel Queues subscribers (built into a private function at deploy time)."""

from __future__ import annotations

import asyncio
from typing import TypedDict

from vercel.queue import Topic, subscribe

from app.services.jobs import run_rulebook_extraction_job


class RulebookJob(TypedDict):
    job_id: int
    store_id: int
    use_mock: bool


# Keep the topic name in sync with app.services.job_queue.
rulebook_extraction = Topic[RulebookJob]("rulebook-extraction")


@subscribe(topic=rulebook_extraction, max_attempts=3)
async def handle_rulebook_extraction(payload: RulebookJob) -> None:
    """Run a queued rulebook extraction outside the request lifecycle."""
    await asyncio.to_thread(
        run_rulebook_extraction_job,
        int(payload["job_id"]),
        int(payload["store_id"]),
        bool(payload.get("use_mock", False)),
    )
