from unittest.mock import MagicMock, patch

import pytest
from langchain_core.runnables import RunnableLambda

from src.core.agents import chains


def _clear_chain_caches() -> None:
    """Clear lru_cache on all chain/model factories in src.core.agents.chains."""
    chains.get_bound_model.cache_clear()
    chains.get_memory_model.cache_clear()
    chains.get_chat_chain.cache_clear()
    chains.get_memory_chain.cache_clear()
    chains.get_summary_chain.cache_clear()


def test_chain_factories_build_and_cache_runnables() -> None:
    """Lazy chain factories bind tools/schemas and cache per mode."""
    _clear_chain_caches()
    dummy_runnable = RunnableLambda(lambda x: "ok")
    mock_llm = MagicMock()
    mock_llm.bind_tools.return_value = dummy_runnable
    mock_llm.with_structured_output.return_value = dummy_runnable

    try:
        with patch("src.core.agents.chains.get_llm", return_value=mock_llm):
            bound = chains.get_bound_model("online")
            mem_model = chains.get_memory_model("online")
            chat_chain = chains.get_chat_chain("online")
            mem_chain = chains.get_memory_chain("online")
            summary_chain = chains.get_summary_chain("online")

            assert bound is dummy_runnable
            assert mem_model is dummy_runnable
            assert chat_chain is chains.get_chat_chain("online")
            assert mem_chain is chains.get_memory_chain("online")
            assert summary_chain is chains.get_summary_chain("online")
            mock_llm.bind_tools.assert_called_once()
            mock_llm.with_structured_output.assert_called_once()
    finally:
        _clear_chain_caches()


def test_chains_getattr_resolves_legacy_constants_and_rejects_unknown() -> None:
    """Module __getattr__ resolves legacy chain names and raises AttributeError otherwise."""
    dummy_chain = MagicMock()
    with patch("src.core.agents.chains.get_chat_chain", return_value=dummy_chain) as mock_factory:
        assert chains.__getattr__("CHAT_CHAIN") is dummy_chain
        mock_factory.assert_called_once_with("online")

    with pytest.raises(AttributeError, match="NO_SUCH_CHAIN"):
        chains.__getattr__("NO_SUCH_CHAIN")
