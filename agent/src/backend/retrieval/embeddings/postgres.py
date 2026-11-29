"""Exact account-scoped cosine search over PostgreSQL pgvector rows."""

from __future__ import annotations

from collections.abc import Sequence

from backend.database import get_pool
from utils.authorization import authorized_account_id
from backend.retrieval._models import RetrievalPoint, SearchHit
from backend.retrieval._postgres import replace_vector, upsert_document
from backend.retrieval._text import payload_text, tokenize
from utils.settings import AppSettings, get_settings


def _pgvector_literal(vector: Sequence[float]) -> str:
    if not vector:
        raise ValueError("An embedding vector cannot be empty")
    return "[" + ",".join(format(float(value), ".9g") for value in vector) + "]"


class PostgresVectorIndex:
    """Persist one active model/dimension vector per account-owned point."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self.settings = settings or get_settings()

    async def add_point(self, point: RetrievalPoint, vector: Sequence[float]) -> None:
        if len(vector) != self.settings.retrieval_embedding_num_dimensions:
            raise ValueError("Embedding dimensions do not match RETRIEVAL_EMBEDDING_NUM_DIMENSIONS")
        async with get_pool().connection() as conn, conn.transaction():
            await upsert_document(
                conn,
                point,
                payload_text(point.content),
                len(tokenize(payload_text(point.content))),
            )
            await replace_vector(
                conn,
                point,
                vector,
                model_name=self.settings.retrieval_embedding_model,
                num_dimensions=self.settings.retrieval_embedding_num_dimensions,
            )

    async def remove_point(self, point_id: str) -> bool:
        account_id = await authorized_account_id()
        async with get_pool().connection() as conn:
            cursor = await conn.execute(
                "DELETE FROM retrieval_documents WHERE account_id = %s AND point_id = %s",
                (account_id, point_id),
            )
            return cursor.rowcount > 0

    async def search(self, vector: Sequence[float], *, limit: int = 10) -> Sequence[SearchHit]:
        account_id = await authorized_account_id()
        if limit < 1:
            raise ValueError("limit must be positive")
        if len(vector) != self.settings.retrieval_embedding_num_dimensions:
            raise ValueError("Query embedding dimensions do not match configured dimensions")
        literal = _pgvector_literal(vector)
        async with get_pool().connection() as conn:
            cursor = await conn.execute(
                """SELECT d.point_id, 1 - (v.embedding <=> %s::vector) AS score, d.metadata
                   FROM retrieval_vectors v
                   JOIN retrieval_documents d USING (account_id, point_id)
                   WHERE v.account_id = %s AND v.model_name = %s AND v.num_dimensions = %s
                   ORDER BY v.embedding <=> %s::vector, d.point_id
                   LIMIT %s""",
                (
                    literal,
                    account_id,
                    self.settings.retrieval_embedding_model,
                    self.settings.retrieval_embedding_num_dimensions,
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
