"""PostgreSQL inverted index with BM25 scoring and account-scoped postings."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from utils.authorization import authorized_account_id

from backend.database import get_pool
from backend.memory.retrieval._models import RetrievalScope, SearchHit, TextPoint
from backend.memory.retrieval._text import tokenize
from backend.memory.retrieval.protocol import PreparedIndexWrite, TextIndexProtocol


class PostgresBM25Index(TextIndexProtocol):
    """Persist terms as an inverted index and score matches with Okapi BM25."""

    def __init__(self, *, k1: float = 1.2, b: float = 0.75) -> None:
        if k1 <= 0 or not 0 <= b <= 1:
            raise ValueError("BM25 requires k1 > 0 and 0 <= b <= 1")
        self.k1 = k1
        self.b = b

    async def prepare_point(self, point: TextPoint) -> PreparedIndexWrite:
        """Tokenize a document and prepare its postings for the shared transaction."""
        frequencies = Counter(tokenize(point.text))

        point_id = point.point_id

        async def write(conn: AsyncConnection[Any]) -> None:
            account_id = await authorized_account_id(connection=conn)
            await conn.execute(
                """UPDATE retrieval_documents SET document_length = %s
                   WHERE account_id = %s AND point_id = %s""",
                (frequencies.total(), account_id, point_id),
            )
            await conn.execute(
                "DELETE FROM retrieval_terms WHERE account_id = %s AND point_id = %s",
                (account_id, point_id),
            )
            if frequencies:
                async with conn.cursor() as cursor:
                    await cursor.executemany(
                        """INSERT INTO retrieval_terms (account_id, point_id, term, term_frequency)
                           VALUES (%s, %s, %s, %s)""",
                        [
                            (account_id, point_id, term, frequency)
                            for term, frequency in frequencies.items()
                        ],
                    )

        return write

    async def search(
        self, text: str, *, limit: int, scope: RetrievalScope | None = None
    ) -> Sequence[SearchHit]:
        """Return the highest scoring lexical matches."""
        account_id = await authorized_account_id()
        if limit < 1:
            raise ValueError("limit must be positive")
        query_terms = list(dict.fromkeys(tokenize(text)))
        if not query_terms:
            return []
        scope = scope or RetrievalScope()
        point_ids = list(scope.point_ids) if scope.point_ids is not None else None
        sql = """WITH query_terms AS (
                     SELECT term FROM unnest(%s::text[]) AS term
                     WHERE to_tsvector('english', term) <> ''::tsvector
                   ), eligible AS (
                     SELECT account_id, point_id, document_length, metadata FROM retrieval_documents
                     WHERE account_id = %s AND starts_with(point_id, %s)
                       AND (%s::text[] IS NULL OR point_id = ANY(%s::text[]))
                   ), corpus AS (
                     SELECT count(*)::float8 AS n,
                            greatest(coalesce(avg(document_length), 0), 1)::float8 AS avgdl
                     FROM eligible
                   ), term_stats AS (
                     SELECT q.term, count(d.point_id)::float8 AS df
                     FROM query_terms q
                     LEFT JOIN retrieval_terms t
                       ON t.account_id = %s AND t.term = q.term
                     LEFT JOIN eligible d USING (account_id, point_id)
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
                   JOIN eligible d
                     ON d.account_id = t.account_id AND d.point_id = t.point_id
                   CROSS JOIN corpus c
                   WHERE t.account_id = %s
                   GROUP BY d.point_id, d.metadata
                   ORDER BY score DESC, d.point_id ASC
                   LIMIT %s"""
        async with get_pool().connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(
                sql,
                (
                    query_terms,
                    account_id,
                    scope.point_prefix,
                    point_ids,
                    point_ids,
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
