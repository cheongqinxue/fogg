"""Exact account-scoped cosine search over PostgreSQL pgvector rows."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from utils.authorization import authorized_account_id
from utils.settings import AppSettings, get_settings

from backend.database import get_pool
from backend.memory.retrieval._models import RetrievalScope, SearchHit
from backend.memory.retrieval.embeddings.protocol import VectorIndexProtocol


def _pgvector_literal(vector: Sequence[float]) -> str:
    if not vector:
        raise ValueError("An embedding vector cannot be empty")
    return "[" + ",".join(format(float(value), ".9g") for value in vector) + "]"


class PostgresVectorIndex(VectorIndexProtocol):
    """Persist one active model/dimension vector per account-owned point."""

    def __init__(self, settings: AppSettings | None = None, *, namespace: str = "") -> None:
        self.settings = settings or get_settings()
        self.model_name = namespace + self.settings.retrieval_embedding_model

    async def write(
        self, conn: AsyncConnection[Any], point_id: str, vector: Sequence[float]
    ) -> None:
        """Replace a vector in the configured model partition."""
        if len(vector) != self.settings.retrieval_embedding_num_dimensions:
            raise ValueError("Embedding dimensions do not match RETRIEVAL_EMBEDDING_NUM_DIMENSIONS")
        account_id = await authorized_account_id(connection=conn)
        model_name = self.model_name
        num_dimensions = self.settings.retrieval_embedding_num_dimensions
        literal = _pgvector_literal(vector)
        await conn.execute(
            """DELETE FROM retrieval_vectors
               WHERE account_id = %s AND point_id = %s AND model_name = %s AND num_dimensions = %s""",
            (account_id, point_id, model_name, num_dimensions),
        )
        await conn.execute(
            """INSERT INTO retrieval_vectors
                   (account_id, point_id, model_name, num_dimensions, embedding)
               VALUES (%s, %s, %s, %s, %s::vector)""",
            (account_id, point_id, model_name, num_dimensions, literal),
        )

    async def search(
        self, vector: Sequence[float], *, limit: int = 10, scope: RetrievalScope | None = None
    ) -> Sequence[SearchHit]:
        account_id = await authorized_account_id()
        if limit < 1:
            raise ValueError("limit must be positive")
        if len(vector) != self.settings.retrieval_embedding_num_dimensions:
            raise ValueError("Query embedding dimensions do not match configured dimensions")
        scope = scope or RetrievalScope()
        point_ids = list(scope.point_ids) if scope.point_ids is not None else None
        literal = _pgvector_literal(vector)
        async with get_pool().connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(
                """SELECT d.point_id, 1 - (v.embedding <=> %s::vector) AS score, d.metadata
                   FROM retrieval_vectors v
                   JOIN retrieval_documents d USING (account_id, point_id)
                   WHERE v.account_id = %s AND v.model_name = %s AND v.num_dimensions = %s
                     AND starts_with(v.point_id, %s)
                     AND (%s::text[] IS NULL OR v.point_id = ANY(%s::text[]))
                   ORDER BY v.embedding <=> %s::vector, d.point_id
                   LIMIT %s""",
                (
                    literal,
                    account_id,
                    self.model_name,
                    self.settings.retrieval_embedding_num_dimensions,
                    scope.point_prefix,
                    point_ids,
                    point_ids,
                    literal,
                    limit,
                ),
            )
            rows = await cursor.fetchall()
        return [
            SearchHit(
                point_id=row["point_id"],
                score=float(row["score"]),
                metadata=row["metadata"],
                sources=("embedding",),
            )
            for row in rows
        ]
