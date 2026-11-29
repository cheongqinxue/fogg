"""Lexical retrieval adapters for spelling-sensitive terminology."""

from backend.retrieval.bm25.protocol import LexicalIndex
from backend.retrieval.bm25.postgres import PostgresBM25Index

__all__ = ["LexicalIndex", "PostgresBM25Index"]
