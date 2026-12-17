"""Replay a failed pipeline run from its failed stage through the normal worker."""

import argparse
import asyncio
from uuid import UUID

from backend.database import get_pool, init_database, shutdown_database
from backend.pipeline._models import StageMessage
from backend.pipeline.postgres import SOURCE_COLUMNS, send


async def replay_dead_letter(document_id: UUID, failed_run: int) -> bool:
    """Schedule one replay of the current failed run. Requires operator DB access."""
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            """SELECT d.document_id, d.run_number, d.idea_id, d.message_id, d.itinerary_version_id, l.stage
               FROM pipeline_documents d
               JOIN pipeline_dead_letters l USING (document_id, run_number)
               WHERE d.document_id = %s AND d.run_number = %s AND d.stage = 'failed'
               FOR UPDATE OF d""",
            (document_id, failed_run),
        )
        row = await cursor.fetchone()
        if row is None:
            return False
        run = row["run_number"] + 1
        await conn.execute(
            "UPDATE pipeline_documents SET run_number = %s, stage = %s WHERE document_id = %s",
            (run, row["stage"], document_id),
        )
        queue = next(name for name, column in SOURCE_COLUMNS.items() if row[column] is not None)
        await send(
            conn, queue, StageMessage(document_id=document_id, run_number=run, stage=row["stage"])
        )
    return True


async def _main(document_id: UUID, failed_run: int) -> None:
    await init_database()
    try:
        if not await replay_dead_letter(document_id, failed_run):
            raise SystemExit("No current failed run matches that document and run number.")
        print("Replay queued.")
    finally:
        await shutdown_database()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document_id", type=UUID)
    parser.add_argument("failed_run", type=int)
    args = parser.parse_args()
    asyncio.run(_main(args.document_id, args.failed_run))
