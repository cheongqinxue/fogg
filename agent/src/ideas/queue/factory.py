"""Select the queue engine used by the Ideas service."""

from ideas.queue.postgres import PostgresIdeasQueue
from ideas.queue.protocol import IdeasQueue


def get_ideas_queue() -> IdeasQueue:
    """Return the configured queue adapter."""
    return PostgresIdeasQueue()
