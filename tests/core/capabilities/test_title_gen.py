from unittest.mock import MagicMock, patch

from src.core.capabilities.title_gen import generate_title


def test_generate_title_empty_history() -> None:
    """Verify empty history returns default title without calling LLM chain."""
    with patch("src.core.capabilities.title_gen.CHAIN") as mock_chain:
        res = generate_title("thread-1", "")

    assert res == "New Conversation"
    mock_chain.invoke.assert_not_called()


def test_generate_title_invokes_chain_and_saves() -> None:
    """Verify generate_title invokes CHAIN and persists the title."""
    mock_chain = MagicMock()
    mock_chain.invoke.return_value = "Python Refactoring"

    with (
        patch("src.core.capabilities.title_gen.CHAIN", mock_chain),
        patch("src.core.capabilities.title_gen.save_row") as mock_save,
    ):
        res = generate_title("thread-1", "User: Help refactor")

    assert res == "Python Refactoring"
    mock_chain.invoke.assert_called_once_with(input={"conversation_history": "User: Help refactor"})
    mock_save.assert_called_once_with(thread_id="thread-1", thread_name="Python Refactoring")


def test_generate_title_local_mode_invokes_local_chain() -> None:
    """Verify generate_title routes to LOCAL_CHAIN when model_mode is 'local'."""
    mock_local_chain = MagicMock()
    mock_local_chain.invoke.return_value = "Local Summary Title"
    mock_online_chain = MagicMock()

    with (
        patch("src.core.capabilities.title_gen.LOCAL_CHAIN", mock_local_chain),
        patch("src.core.capabilities.title_gen.CHAIN", mock_online_chain),
        patch("src.core.capabilities.title_gen.save_row") as mock_save,
    ):
        res = generate_title("thread-2", "User: Local test", model_mode="local")

    assert res == "Local Summary Title"
    mock_local_chain.invoke.assert_called_once_with(input={"conversation_history": "User: Local test"})
    mock_online_chain.invoke.assert_not_called()
    mock_save.assert_called_once_with(thread_id="thread-2", thread_name="Local Summary Title")


def test_lazy_llm_init_caches_chains() -> None:
    """Verify get_title_chain and get_chat_chain lazily initialize and cache per mode."""
    from langchain_core.runnables import RunnableLambda

    from src.core.agents.chains import get_chat_chain
    from src.core.capabilities.title_gen import get_title_chain

    get_title_chain.cache_clear()
    get_chat_chain.cache_clear()

    dummy_model = RunnableLambda(lambda x: x)
    with (
        patch("src.core.capabilities.title_gen.get_llm", return_value=dummy_model) as mock_title_llm,
        patch(
            "src.core.agents.chains.get_llm", return_value=MagicMock(bind_tools=lambda tools: dummy_model)
        ) as mock_chat_llm,
    ):
        t1 = get_title_chain("online")
        t2 = get_title_chain("online")
        c1 = get_chat_chain("local")
        c2 = get_chat_chain("local")

    assert t1 is t2
    assert c1 is c2
    mock_title_llm.assert_called_once()
    mock_chat_llm.assert_called_once()
    get_title_chain.cache_clear()
    get_chat_chain.cache_clear()
