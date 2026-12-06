from unittest.mock import MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END
from langgraph.types import Command

from src.core.capabilities.memory import DecisionSchema
from src.core.workflow.nodes import _get_model_mode, approve_tools, chat, memory, summarize


def test_approve_tools() -> None:
    """Test that the approve_tools node correctly interrupts the graph."""
    # Simulate tool request state
    state = {
        "messages": [
            AIMessage(
                content="Need approval",
                tool_calls=[{"name": "web_search", "args": {}, "id": "call_67"}],
            )
        ]
    }
    config = {"configurable": {"thread_id": "thread_67"}}

    # Node should interrupt for human approval
    with patch("src.core.workflow.nodes.interrupt") as mock_interrupt:
        from langgraph.errors import GraphInterrupt
        from langgraph.types import Interrupt

        mock_interrupt.side_effect = GraphInterrupt([Interrupt(value="mock interrupt")])

        with pytest.raises(GraphInterrupt):
            approve_tools(state, config)


def test_approve_tools_denied() -> None:
    """Test that approve_tools exits the parent graph when approval is denied."""
    state = {
        "messages": [
            AIMessage(
                content="Need approval",
                tool_calls=[{"name": "web_search", "args": {}, "id": "call_67"}],
            )
        ]
    }
    config = {"configurable": {"thread_id": "thread_67"}}

    with patch("src.core.workflow.nodes.interrupt", return_value=False):
        result = approve_tools(state, config)
        assert isinstance(result, Command)
        assert result.goto == END
        assert result.graph == Command.PARENT


def test_chat_node() -> None:
    """Test the chat node's ability to process messages and return a response."""
    state = {"messages": [HumanMessage(content="Hello")]}
    config = {"configurable": {"thread_id": "thread_67", "user_id": "user_67"}}
    mock_store = MagicMock()

    mock_chain = MagicMock()
    mock_chain.invoke.return_value = AIMessage(content="Hi there")

    # Mock dependencies to isolate chat node
    with (
        patch("src.core.workflow.nodes.CHAT_CHAIN", mock_chain),
        patch("src.core.workflow.nodes.get_namespace", return_value=("user_id", "user_67")),
        patch("src.core.workflow.nodes.get_memories", return_value="some memory"),
    ):
        result = chat(state, config, mock_store)
        assert len(result["messages"]) == 1
        assert result["messages"][0].content == "Hi there"


def test_chat_node_strips_trailing_ai_messages() -> None:
    """Test that chat strips trailing AIMessage entries before invoking CHAT_CHAIN."""
    human_msg = HumanMessage(content="Hello")
    state = {"messages": [human_msg, AIMessage(content="Tool execution was rejected.")]}
    config = {"configurable": {"thread_id": "thread_67", "user_id": "user_67"}}
    mock_store = MagicMock()

    mock_chain = MagicMock()
    mock_chain.invoke.return_value = AIMessage(content="Fresh reply")

    with (
        patch("src.core.workflow.nodes.CHAT_CHAIN", mock_chain),
        patch("src.core.workflow.nodes.get_namespace", return_value=("user_id", "user_67")),
        patch("src.core.workflow.nodes.get_memories", return_value="some memory"),
    ):
        result = chat(state, config, mock_store)
        assert len(result["messages"]) == 1
        assert result["messages"][0].content == "Fresh reply"
        invoked_input = mock_chain.invoke.call_args.kwargs["input"]
        assert invoked_input["messages"] == [human_msg]


def test_summarize() -> None:
    """Test the summarize node's ability to summarize long conversations."""
    # Simulate long conversation
    state = {"messages": [HumanMessage(content="A" * 100)] * 10, "messages_summary": ""}
    config = {"configurable": {"thread_id": "test"}}
    mock_store = MagicMock()

    mock_chain = MagicMock()
    mock_chain.invoke.return_value = "This is a summary"

    # Mock summary chain and force high token count
    with (
        patch("src.core.workflow.nodes.SUMMARY_CHAIN", mock_chain),
        patch("src.core.workflow.nodes.count_tokens_approximately", return_value=8500),
    ):
        result = summarize(state, config, mock_store)

        assert hasattr(result, "update") or result is not None
        invoked_messages = mock_chain.invoke.call_args.kwargs["input"]["messages"]
        assert len(invoked_messages) == 6
        assert len(result.update["messages"]) == 6


def test_chat_node_sanitizes_unanswered_tool_calls() -> None:
    """Test that chat strips unanswered tool_calls from prior rejected turns."""
    first_human = HumanMessage(content="Search the web")
    rejected_ai = AIMessage(
        content="",
        tool_calls=[{"name": "web_search", "args": {"search_query": "test"}, "id": "call_rejected"}],
    )
    rejection_note = AIMessage(content="Tool execution was rejected.")
    second_human = HumanMessage(content="Just answer directly")
    state = {"messages": [first_human, rejected_ai, rejection_note, second_human]}
    config = {"configurable": {"thread_id": "thread_67", "user_id": "user_67"}}
    mock_store = MagicMock()

    mock_chain = MagicMock()
    mock_chain.invoke.return_value = AIMessage(content="Direct answer")

    with (
        patch("src.core.workflow.nodes.CHAT_CHAIN", mock_chain),
        patch("src.core.workflow.nodes.get_namespace", return_value=("user_id", "user_67")),
        patch("src.core.workflow.nodes.get_memories", return_value="some memory"),
    ):
        result = chat(state, config, mock_store)
        assert result["messages"][0].content == "Direct answer"
        invoked_messages = mock_chain.invoke.call_args.kwargs["input"]["messages"]
        assert invoked_messages == [first_human, rejection_note, second_human]


def test_chat_node_local_mode() -> None:
    """Test that chat routes to LOCAL_CHAT_CHAIN when configurable.model_mode is 'local'."""
    state = {"messages": [HumanMessage(content="Hello local")]}
    config = {"configurable": {"thread_id": "thread_67", "user_id": "user_67", "model_mode": "local"}}
    mock_store = MagicMock()

    mock_local_chain = MagicMock()
    mock_local_chain.invoke.return_value = AIMessage(content="Local reply")
    mock_online_chain = MagicMock()

    with (
        patch("src.core.workflow.nodes.LOCAL_CHAT_CHAIN", mock_local_chain),
        patch("src.core.workflow.nodes.CHAT_CHAIN", mock_online_chain),
        patch("src.core.workflow.nodes.get_namespace", return_value=("user_id", "user_67")),
        patch("src.core.workflow.nodes.get_memories", return_value="some memory"),
    ):
        result = chat(state, config, mock_store)

    assert len(result["messages"]) == 1
    assert result["messages"][0].content == "Local reply"
    mock_local_chain.invoke.assert_called_once()
    mock_online_chain.invoke.assert_not_called()


def test_memory_node_local_mode() -> None:
    """Test that memory routes to LOCAL_MEMORY_CHAIN when configurable.model_mode is 'local'."""
    state = {"messages": [HumanMessage(content="Remember I like tea")]}
    config = {"configurable": {"thread_id": "thread_67", "user_id": "user_67", "model_mode": "local"}}
    mock_store = MagicMock()

    mock_local_chain = MagicMock()
    mock_local_chain.invoke.return_value = DecisionSchema(update_memory=False, memories=[])
    mock_online_chain = MagicMock()

    with (
        patch("src.core.workflow.nodes.LOCAL_MEMORY_CHAIN", mock_local_chain),
        patch("src.core.workflow.nodes.MEMORY_CHAIN", mock_online_chain),
        patch("src.core.workflow.nodes.get_namespace", return_value=("user_id", "user_67")),
        patch("src.core.workflow.nodes.get_memories", return_value=""),
    ):
        result = memory(state, config, mock_store)

    assert result == {}
    mock_local_chain.invoke.assert_called_once()
    mock_online_chain.invoke.assert_not_called()


def test_summarize_node_local_mode() -> None:
    """Test that summarize routes to LOCAL_SUMMARY_CHAIN when configurable.model_mode is 'local'."""
    state = {"messages": [HumanMessage(content="A" * 50, id=f"m_{i}") for i in range(6)], "messages_summary": ""}
    config = {"configurable": {"thread_id": "test", "model_mode": "local"}}
    mock_store = MagicMock()

    mock_local_chain = MagicMock()
    mock_local_chain.invoke.return_value = "Local summary"
    mock_online_chain = MagicMock()

    with (
        patch("src.core.workflow.nodes.LOCAL_SUMMARY_CHAIN", mock_local_chain),
        patch("src.core.workflow.nodes.SUMMARY_CHAIN", mock_online_chain),
    ):
        result = summarize(state, config, mock_store)

    assert isinstance(result, Command)
    assert result.update["messages_summary"] == "Local summary"
    mock_local_chain.invoke.assert_called_once()
    mock_online_chain.invoke.assert_not_called()


def test_memory_node_skips_gracefully_on_local_parse_failure() -> None:
    """memory() returns {} without raising when local structured output parsing fails."""
    state = {"messages": [HumanMessage(content="hi")]}
    config = {"configurable": {"user_id": "u1", "model_mode": "local"}}
    mock_store = MagicMock()

    mock_local_chain = MagicMock()
    mock_local_chain.invoke.side_effect = ValueError("OUTPUT_PARSING_FAILURE: missing importance")

    with (
        patch("src.core.workflow.nodes.get_memories", return_value="None"),
        patch("src.core.workflow.nodes.LOCAL_MEMORY_CHAIN", mock_local_chain),
    ):
        result = memory(state, config, mock_store)

    assert result == {}
    mock_local_chain.invoke.assert_called_once()
    mock_store.put.assert_not_called()


def test_get_model_mode_per_section_and_fallback() -> None:
    """_get_model_mode resolves per-section overrides and falls back to model_mode."""
    cfg = {
        "configurable": {
            "model_mode": "local",
            "model_modes": {"generation": "online", "summary": "invalid"},
        }
    }
    assert _get_model_mode(cfg, "generation") == "online"
    assert _get_model_mode(cfg, "memory") == "local"
    assert _get_model_mode(cfg, "summary") == "local"
    assert _get_model_mode({"configurable": {"model_modes": "bad"}}, "title") == "online"


def test_chat_node_per_node_model_modes_override() -> None:
    """chat() uses model_modes['generation'] over global model_mode."""
    state = {"messages": [HumanMessage(content="Hello")]}
    config = {
        "configurable": {
            "thread_id": "thread_67",
            "user_id": "user_67",
            "model_mode": "online",
            "model_modes": {"generation": "local", "memory": "online"},
        }
    }
    mock_store = MagicMock()
    mock_local_chain = MagicMock()
    mock_local_chain.invoke.return_value = AIMessage(content="Local gen")
    mock_online_chain = MagicMock()

    with (
        patch("src.core.workflow.nodes.LOCAL_CHAT_CHAIN", mock_local_chain),
        patch("src.core.workflow.nodes.CHAT_CHAIN", mock_online_chain),
        patch("src.core.workflow.nodes.get_namespace", return_value=("user_id", "user_67")),
        patch("src.core.workflow.nodes.get_memories", return_value=""),
    ):
        result = chat(state, config, mock_store)

    assert result["messages"][0].content == "Local gen"
    mock_local_chain.invoke.assert_called_once()
    mock_online_chain.invoke.assert_not_called()


def test_memory_node_per_node_model_modes_override() -> None:
    """memory() uses model_modes['memory'] over global model_mode."""
    state = {"messages": [HumanMessage(content="Remember I like coffee")]}
    config = {
        "configurable": {
            "thread_id": "thread_67",
            "user_id": "user_67",
            "model_mode": "local",
            "model_modes": {"memory": "online", "generation": "local"},
        }
    }
    mock_store = MagicMock()
    mock_online_chain = MagicMock()
    mock_online_chain.invoke.return_value = DecisionSchema(update_memory=False, memories=[])
    mock_local_chain = MagicMock()

    with (
        patch("src.core.workflow.nodes.MEMORY_CHAIN", mock_online_chain),
        patch("src.core.workflow.nodes.LOCAL_MEMORY_CHAIN", mock_local_chain),
        patch("src.core.workflow.nodes.get_namespace", return_value=("user_id", "user_67")),
        patch("src.core.workflow.nodes.get_memories", return_value=""),
    ):
        result = memory(state, config, mock_store)

    assert result == {}
    mock_online_chain.invoke.assert_called_once()
    mock_local_chain.invoke.assert_not_called()


def test_summarize_node_per_node_model_modes_override() -> None:
    """summarize() uses model_modes['summary'] over global model_mode."""
    state = {"messages": [HumanMessage(content="A" * 50, id=f"m_{i}") for i in range(6)], "messages_summary": ""}
    config = {
        "configurable": {
            "thread_id": "test",
            "model_mode": "online",
            "model_modes": {"summary": "local", "generation": "online"},
        }
    }
    mock_store = MagicMock()
    mock_local_chain = MagicMock()
    mock_local_chain.invoke.return_value = "Local summary"
    mock_online_chain = MagicMock()

    with (
        patch("src.core.workflow.nodes.LOCAL_SUMMARY_CHAIN", mock_local_chain),
        patch("src.core.workflow.nodes.SUMMARY_CHAIN", mock_online_chain),
    ):
        result = summarize(state, config, mock_store)

    assert isinstance(result, Command)
    assert result.update["messages_summary"] == "Local summary"
    mock_local_chain.invoke.assert_called_once()
    mock_online_chain.invoke.assert_not_called()


def test_route_summary_threshold() -> None:
    """route_summary returns 'summarize' above MAX_TOKENS and END at or below."""
    from langgraph.graph import END

    from src.core.workflow.nodes import route_summary

    short_state = {"messages": [HumanMessage(content="hi")], "messages_summary": ""}
    with patch("src.core.workflow.nodes.count_tokens_approximately", return_value=10):
        assert route_summary(short_state).goto == END

    with patch("src.core.workflow.nodes.count_tokens_approximately", return_value=999_999):
        assert route_summary(short_state).goto == "summarize"


def test_approve_tools_approved_routes_to_use_tools() -> None:
    """approve_tools returns Command(goto='use_tools') when approved=True."""
    from src.core.workflow.nodes import approve_tools

    ai_msg = AIMessage(content="", tool_calls=[{"name": "math_eval", "args": {"expression": "1+1"}, "id": "tc1"}])
    state = {"messages": [ai_msg]}
    with patch("src.core.workflow.nodes.interrupt", return_value=True) as mock_int:
        result = approve_tools(state, {})

    assert isinstance(result, Command)
    assert result.goto == "use_tools"
    payload = mock_int.call_args[0][0]
    assert "math_eval({'expression': '1+1'})" in payload["required_tools"]


def test_memory_node_stores_facts_when_update_memory_true() -> None:
    """memory() calls store.put() when DecisionSchema.update_memory is True."""
    from types import SimpleNamespace

    decision = SimpleNamespace(
        update_memory=True,
        memories=[SimpleNamespace(key="pref_lang", value="User likes Python", importance="high")],
    )
    mock_chain = MagicMock()
    mock_chain.invoke.return_value = decision
    mock_store = MagicMock()
    state = {"messages": [HumanMessage(content="I like Python")]}
    config = {"configurable": {"user_id": "u1", "model_mode": "online"}}

    with (
        patch("src.core.workflow.nodes.get_memories", return_value="None"),
        patch("src.core.workflow.nodes.MEMORY_CHAIN", mock_chain),
    ):
        result = memory(state, config, mock_store)

    assert result == {}
    mock_store.put.assert_called_once()


def test_summarize_skips_when_four_or_fewer_messages() -> None:
    """summarize() returns Command(graph=Command.PARENT) without invoking chain on <=4 messages."""
    state = {"messages": [HumanMessage(content="hi", id=f"m_{i}") for i in range(4)], "messages_summary": ""}
    mock_chain = MagicMock()
    with patch("src.core.workflow.nodes.SUMMARY_CHAIN", mock_chain):
        result = summarize(state, {"configurable": {}}, MagicMock())

    assert isinstance(result, Command)
    mock_chain.invoke.assert_not_called()
