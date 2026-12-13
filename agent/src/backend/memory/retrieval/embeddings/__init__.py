"""Dense embedding generation and vector-index adapters."""

from backend.memory.retrieval.embeddings.index import SemanticTextIndex
from backend.memory.retrieval.embeddings.ollama import OllamaEmbeddingModel
from backend.memory.retrieval.embeddings.postgres import PostgresVectorIndex
from backend.memory.retrieval.embeddings.protocol import EmbeddingModelProtocol, VectorIndexProtocol
from backend.memory.retrieval.embeddings.sentence_transformer import (
    SentenceTransformerEmbeddingModel,
)

__all__ = [
    "EmbeddingModelProtocol",
    "OllamaEmbeddingModel",
    "PostgresVectorIndex",
    "SemanticTextIndex",
    "SentenceTransformerEmbeddingModel",
    "VectorIndexProtocol",
]
