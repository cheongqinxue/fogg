"""Shared SQL writes for the replaceable PostgreSQL retrieval adapters."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

from backend.retrieval._models import RetrievalPoint
from psycopg.types.json import Jsonb
from utils.authorization import authorized_account_id


async def upsert_document(
    conn: Any,
    point: RetrievalPoint,
    search_text: str,
    length: int,
) -> None:
    account_id = await authorized_account_id(connection=conn)
    await conn.execute(
        """INSERT INTO retrieval_documents
               (account_id, point_id, search_text, metadata, document_length)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (account_id, point_id) DO UPDATE SET
               search_text = EXCLUDED.search_text,
               metadata = EXCLUDED.metadata,
               document_length = EXCLUDED.document_length,
               updated_at = now()""",
        (account_id, point.point_id, search_text, Jsonb(dict(point.metadata)), length),
    )


async def replace_terms(conn: Any, point: RetrievalPoint, frequencies: Counter[str]) -> None:
    account_id = await authorized_account_id(connection=conn)
    await conn.execute(
        "DELETE FROM retrieval_terms WHERE account_id = %s AND point_id = %s",
        (account_id, point.point_id),
    )
    if frequencies:
        async with conn.cursor() as cursor:
            await cursor.executemany(
                """INSERT INTO retrieval_terms (account_id, point_id, term, term_frequency)
                   VALUES (%s, %s, %s, %s)""",
                [
                    (account_id, point.point_id, term, frequency)
                    for term, frequency in frequencies.items()
                ],
            )


async def replace_vector(
    conn: Any,
    point: RetrievalPoint,
    vector: Sequence[float],
    *,
    model_name: str,
    num_dimensions: int,
) -> None:
    account_id = await authorized_account_id(connection=conn)
    literal = "[" + ",".join(format(float(value), ".9g") for value in vector) + "]"
    await conn.execute(
        """DELETE FROM retrieval_vectors
           WHERE account_id = %s AND point_id = %s AND model_name = %s AND num_dimensions = %s""",
        (account_id, point.point_id, model_name, num_dimensions),
    )
    await conn.execute(
        """INSERT INTO retrieval_vectors
               (account_id, point_id, model_name, num_dimensions, embedding)
           VALUES (%s, %s, %s, %s, %s::vector)""",
        (account_id, point.point_id, model_name, num_dimensions, literal),
    )
