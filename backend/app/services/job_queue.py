"""Queue producer helpers with a graceful local fallback."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

RULEBOOK_EXTRACTION_TOPIC = "rulebook-extraction"


def enqueue_rulebook_extraction(job_id: int, store_id: int, use_mock: bool) -> bool:
    """Publish an extraction job to Vercel Queues.

    Returns False when the queue SDK is unavailable or the send fails so the
    caller can fall back to in-process BackgroundTasks (local development).
    """
    try:
        from vercel.queue.sync import QueueClient

        QueueClient().send(
            RULEBOOK_EXTRACTION_TOPIC,
            {"job_id": job_id, "store_id": store_id, "use_mock": use_mock},
            idempotency_key=f"rulebook-job-{job_id}",
        )
        return True
    except Exception:
        logger.exception("Could not enqueue rulebook extraction job %s", job_id)
        return False
