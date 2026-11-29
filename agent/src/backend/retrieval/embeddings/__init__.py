"""Dense embedding generation and vector-index adapters."""

from backend.retrieval.embeddings.protocol import EmbeddingModel, VectorIndex
from backend.retrieval.embeddings.postgres import PostgresVectorIndex
from backend.retrieval.embeddings.sentence_transformer import SentenceTransformerEmbeddingModel

__all__ = [
    "EmbeddingModel",
    "PostgresVectorIndex",
    "SentenceTransformerEmbeddingModel",
    "VectorIndex",
]
