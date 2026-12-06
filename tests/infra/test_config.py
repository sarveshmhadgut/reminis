from unittest.mock import MagicMock, patch

import pytest

from src.exception import MyException
from src.infra.config import get_llm, get_llm_params, get_local_llm, get_runnable_config


def test_get_local_llm_instantiates_chat_ollama() -> None:
    """Verify get_local_llm initializes ChatOllama with provided parameters."""
    mock_ollama_instance = MagicMock()
    with patch("src.infra.config.ChatOllama", return_value=mock_ollama_instance) as mock_cls:
        res = get_local_llm({"model": "qwen2.5:3b", "temperature": 0.7})

    assert res is mock_ollama_instance
    mock_cls.assert_called_once_with(model="qwen2.5:3b", temperature=0.7)


def test_get_llm_mode_selection() -> None:
    """Verify get_llm dispatches between ChatGoogleGenerativeAI and ChatOllama by mode."""
    mock_online = MagicMock()
    mock_local = MagicMock()

    with (
        patch("src.infra.config.ChatGoogleGenerativeAI", return_value=mock_online) as mock_google_cls,
        patch("src.infra.config.ChatOllama", return_value=mock_local) as mock_ollama_cls,
    ):
        online_res = get_llm({"model": "gemini-4-hydrogen"})
        local_res = get_llm({"model": "qwen2.5:3b", "temperature": 0.7}, mode="local")

    assert online_res is mock_online
    assert local_res is mock_local
    mock_google_cls.assert_called_once_with(model="gemini-4-hydrogen")
    mock_ollama_cls.assert_called_once_with(model="qwen2.5:3b", temperature=0.7)


def test_get_llm_invalid_mode_raises_my_exception() -> None:
    """Verify get_llm raises MyException for unsupported mode values."""
    with pytest.raises(MyException):
        get_llm({"model": "gemini-4-hydrogen"}, mode="invalid")  # type: ignore[arg-type]


def test_get_runnable_config_includes_model_mode() -> None:
    """Verify get_runnable_config sets model_mode in configurable with 'online' default."""
    default_cfg = get_runnable_config(thread_id="t1", thread_name="Title")
    local_cfg = get_runnable_config(thread_id="t1", thread_name="Title", model_mode="local")

    assert default_cfg.get("configurable", {}).get("model_mode") == "online"
    assert "model_modes" not in default_cfg.get("configurable", {})
    assert local_cfg.get("configurable", {}).get("model_mode") == "local"


def test_get_runnable_config_includes_model_modes() -> None:
    """Verify get_runnable_config stores per-node model_modes in configurable when provided."""
    modes = {"generation": "local", "title": "online", "summary": "local", "memory": "online"}
    cfg = get_runnable_config(
        thread_id="t1",
        thread_name="Title",
        model_mode="online",
        model_modes=modes,  # type: ignore[arg-type]
    )

    assert cfg.get("configurable", {}).get("model_mode") == "online"
    assert cfg.get("configurable", {}).get("model_modes") == modes


def test_get_llm_params_per_section() -> None:
    """Verify get_llm_params resolves per-section parameters for online and local modes."""
    for section in ("GENERATION", "TITLE", "SUMMARY", "MEMORY"):
        online_params = get_llm_params(section, mode="online")  # type: ignore[arg-type]
        local_params = get_llm_params(section, mode="local")  # type: ignore[arg-type]
        assert "model" in online_params
        assert "model" in local_params


def test_get_llm_params_legacy_flat_fallback() -> None:
    """Verify get_llm_params falls back to legacy flat LLM config when nested sections are absent."""
    legacy_cfg = {"LLM": {"model": "gemini-4-hydrogen", "temperature": 0.9}}
    with patch("src.infra.config.PARAMS_CONFIGS", legacy_cfg):
        res = get_llm_params("GENERATION", mode="online")

    assert res == {"model": "gemini-4-hydrogen", "temperature": 0.9}


def test_get_llm_params_invalid_mode_raises_my_exception() -> None:
    """Verify get_llm_params raises MyException for unsupported mode values."""
    with pytest.raises(MyException):
        get_llm_params("GENERATION", mode="invalid")  # type: ignore[arg-type]
