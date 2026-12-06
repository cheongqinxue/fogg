"""Lexical retrieval adapters for spelling-sensitive terminology."""

from backend.memory.retrieval.bm25.postgres import PostgresBM25Index

__all__ = ["PostgresBM25Index"]
