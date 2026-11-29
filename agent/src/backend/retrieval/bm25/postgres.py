"""PostgreSQL inverted index with BM25 scoring and account-scoped postings."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from backend.database import get_pool
from utils.authorization import authorized_account_id
from backend.retrieval._models import RetrievalPoint, SearchHit
from backend.retrieval._postgres import replace_terms, upsert_document
from backend.retrieval._text import payload_text, tokenize


class PostgresBM25Index:
    """Persist terms as an inverted index and score matches with Okapi BM25."""

    def __init__(self, *, k1: float = 1.2, b: float = 0.75) -> None:
        if k1 <= 0 or not 0 <= b <= 1:
            raise ValueError("BM25 requires k1 > 0 and 0 <= b <= 1")
        self.k1 = k1
        self.b = b

    async def add_point(self, point: RetrievalPoint) -> None:
        text = payload_text(point.content)
        tokens = tokenize(text)
        frequencies = Counter(tokens)
        async with get_pool().connection() as conn, conn.transaction():
            await upsert_document(conn, point, text, len(tokens))
            await replace_terms(conn, point, frequencies)

    async def remove_point(self, point_id: str) -> bool:
        account_id = await authorized_account_id()
        async with get_pool().connection() as conn:
            cursor = await conn.execute(
                "DELETE FROM retrieval_documents WHERE account_id = %s AND point_id = %s",
                (account_id, point_id),
            )
            return cursor.rowcount > 0

    async def search(self, query_text: str, *, limit: int = 10) -> Sequence[SearchHit]:
        account_id = await authorized_account_id()
        if limit < 1:
            raise ValueError("limit must be positive")
        query_terms = list(dict.fromkeys(tokenize(query_text)))
        if not query_terms:
            return []
        sql = """WITH query_terms AS (
                     SELECT unnest(%s::text[]) AS term
                   ), corpus AS (
                     SELECT count(*)::float8 AS n,
                            greatest(coalesce(avg(document_length), 0), 1)::float8 AS avgdl
                     FROM retrieval_documents WHERE account_id = %s
                   ), term_stats AS (
                     SELECT q.term, count(t.point_id)::float8 AS df
                     FROM query_terms q
                     LEFT JOIN retrieval_terms t
                       ON t.account_id = %s AND t.term = q.term
                     GROUP BY q.term
                   )
                   SELECT d.point_id,
                          sum(ln(1 + (c.n - s.df + 0.5) / (s.df + 0.5))
                              * (t.term_frequency * (%s + 1))
                              / (t.term_frequency + %s * (1 - %s
                                  + %s * d.document_length / c.avgdl))) AS score,
                          d.metadata
                   FROM retrieval_terms t
                   JOIN query_terms q ON q.term = t.term
                   JOIN term_stats s ON s.term = t.term
                   JOIN retrieval_documents d
                     ON d.account_id = t.account_id AND d.point_id = t.point_id
                   CROSS JOIN corpus c
                   WHERE t.account_id = %s
                   GROUP BY d.point_id, d.metadata
                   ORDER BY score DESC, d.point_id ASC
                   LIMIT %s"""
        async with get_pool().connection() as conn:
            cursor = await conn.execute(
                sql,
                (
                    query_terms,
                    account_id,
                    account_id,
                    self.k1,
                    self.k1,
                    self.b,
                    self.b,
                    account_id,
                    limit,
                ),
            )
            rows = await cursor.fetchall()
        return [
            SearchHit(
                point_id=row["point_id"],
                score=float(row["score"]),
                metadata=row["metadata"],
                sources=("bm25",),
            )
            for row in rows
        ]
