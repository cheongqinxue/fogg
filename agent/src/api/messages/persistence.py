"""Persist complete node outputs without coupling the graph to API storage."""

from typing import Any
from uuid import UUID

from backend.messages import append_messages
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import BaseMessage


class MessagePersistenceHandler(AsyncCallbackHandler):
    """Archive completed agent/tool node messages before the graph proceeds.

    IDs are assigned before LangGraph reduces the node output, so checkpoint and archive
    records share one identity.
    Streaming token chunks are never saved as completed messages.
    """

    raise_error = True
    run_inline = True

    def __init__(self) -> None:
        self._runs: set[UUID] = set()

    async def on_chain_start(
        self,
        serialized: dict[str, Any] | None,
        inputs: Any,
        *,
        run_id: UUID,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        name = kwargs.get("name")
        if name in {"agent", "tools"} and (metadata or {}).get("langgraph_node") == name:
            self._runs.add(run_id)

    async def on_chain_end(self, outputs: Any, *, run_id: UUID, **kwargs: Any) -> None:
        if run_id not in self._runs:
            return
        self._runs.discard(run_id)
        if isinstance(outputs, dict):
            messages = outputs.get("messages") or []
            if messages:
                if not isinstance(messages, (list, tuple)) or not all(
                    isinstance(message, BaseMessage) for message in messages
                ):
                    raise TypeError("Completed graph messages must be LangChain messages")
                archived = [
                    message
                    for message in messages
                    if message.additional_kwargs.get("lc_source") != "memory_recall"
                ]
                if archived:
                    await append_messages(archived)

    async def on_chain_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self._runs.discard(run_id)
