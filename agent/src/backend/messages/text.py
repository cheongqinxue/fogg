"""Text eligibility rules shared by message indexing and recall."""

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage


def searchable_text(message: BaseMessage) -> str:
    """Select user text and final assistant text, excluding notifications and tools."""
    if message.additional_kwargs.get("lc_source") is not None:
        return ""
    if isinstance(message, AIMessage) and (
        message.tool_calls
        or message.invalid_tool_calls
        or message.additional_kwargs.get("function_call")
    ):
        return ""
    if not isinstance(message, (AIMessage, HumanMessage)):
        return ""
    return message.text.strip()
