"""PGMQ delivery and fencing for the shared ETL processes."""

from typing import Any, Literal

from psycopg import AsyncConnection, sql
from psycopg.types.json import Jsonb

from backend.pipeline._models import PipelineDocument, StageMessage

QueueName = Literal["memory_indexing", "ideas_ingestion", "itinerary_indexing"]

SOURCE_COLUMNS: dict[QueueName, str] = {
    "memory_indexing": "message_id",
    "ideas_ingestion": "idea_id",
    "itinerary_indexing": "itinerary_version_id",
}


async def schedule(
    conn: AsyncConnection[Any],
    queue: QueueName,
    source: str,
    account_id,
    stage: str,
    fingerprint: str,
) -> None:
    """Register the first stage in the transaction that saves its source."""
    column = sql.Identifier(SOURCE_COLUMNS[queue])
    cursor = await conn.execute(
        sql.SQL("""
            INSERT INTO pipeline_documents (account_id, {source}, stage, source_fingerprint)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (account_id, {source}) DO UPDATE
            SET stage = EXCLUDED.stage, source_fingerprint = EXCLUDED.source_fingerprint,
                run_number = pipeline_documents.run_number + 1, stage_results = '{{}}'::jsonb
            WHERE pipeline_documents.source_fingerprint IS DISTINCT FROM EXCLUDED.source_fingerprint
            RETURNING document_id, run_number, stage
        """).format(source=column),
        (account_id, source, stage, fingerprint),
    )
    if row := await cursor.fetchone():
        await send(conn, queue, StageMessage.model_validate(row))


async def send(conn: AsyncConnection[Any], queue: QueueName, message: StageMessage) -> None:
    """Enqueue a reference without including source content or credentials."""
    await conn.execute("SELECT pgmq.send(%s, %s)", (queue, Jsonb(message.model_dump(mode="json"))))


async def load_document(
    conn: AsyncConnection[Any], delivery: StageMessage
) -> PipelineDocument | None:
    """Load a document only when its generation and stage still match the delivery."""
    cursor = await conn.execute(
        """SELECT * FROM pipeline_documents
           WHERE document_id = %s AND run_number = %s AND stage = %s""",
        (delivery.document_id, delivery.run_number, delivery.stage),
    )
    row = await cursor.fetchone()
    return PipelineDocument.model_validate(row) if row else None


async def owns_delivery(
    conn: AsyncConnection[Any], queue: QueueName, msg_id: int, attempt: int
) -> bool:
    """Lock the pinned PGMQ 1.5 lease and reject expiry or a newer claim."""
    cursor = await conn.execute(
        sql.SQL("""
            SELECT msg_id FROM {}
            WHERE msg_id = %s AND read_ct = %s AND vt > clock_timestamp()
            FOR UPDATE
        """).format(sql.Identifier("pgmq", f"q_{queue}")),
        (msg_id, attempt),
    )
    return await cursor.fetchone() is not None
