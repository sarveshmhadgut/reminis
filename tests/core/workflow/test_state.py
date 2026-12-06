from typing import get_type_hints

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.message import add_messages

from src.core.workflow.state import MessagesState


def test_messages_state_schema_keys() -> None:
    """MessagesState defines required messages and optional messages_summary keys."""
    hints = get_type_hints(MessagesState, include_extras=True)
    assert "messages" in hints
    assert "messages_summary" in hints


def test_messages_state_add_messages_reducer() -> None:
    """add_messages appends new messages in order for MessagesState."""
    state: MessagesState = {"messages": [HumanMessage(content="hi")]}
    merged = add_messages(state["messages"], [AIMessage(content="hello")])
    assert len(merged) == 2
    assert merged[0].content == "hi"
    assert merged[1].content == "hello"
