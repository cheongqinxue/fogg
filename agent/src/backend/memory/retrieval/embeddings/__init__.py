"""Dense embedding generation and vector-index adapters."""

from backend.memory.retrieval.embeddings.index import SemanticTextIndex
from backend.memory.retrieval.embeddings.ollama import OllamaEmbeddingModel
from backend.memory.retrieval.embeddings.postgres import PostgresVectorIndex
from backend.memory.retrieval.embeddings.protocol import EmbeddingModel, VectorIndex
from backend.memory.retrieval.embeddings.sentence_transformer import (
    SentenceTransformerEmbeddingModel,
)

__all__ = [
    "EmbeddingModel",
    "OllamaEmbeddingModel",
    "PostgresVectorIndex",
    "SemanticTextIndex",
    "SentenceTransformerEmbeddingModel",
    "VectorIndex",
]
