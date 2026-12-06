from unittest.mock import MagicMock, patch

import pytest

from src.core.tools.web import get_conversion_rate, web_search
from src.exception import MyException


def test_get_conversion_rate_rejects_invalid_currency() -> None:
    """Verify get_conversion_rate rejects non-ISO 3-letter currency codes."""
    with (
        patch("src.core.tools.web.EXCHANGE_RATE_KEY", "test-key"),
        pytest.raises(MyException),
    ):
        get_conversion_rate.invoke({"base_currency": "US1", "target_currency": "EUR"})


def test_get_conversion_rate_success() -> None:
    """Verify get_conversion_rate normalizes codes and parses API response."""
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"result": "success", "conversion_rate": 0.92}

    with (
        patch("src.core.tools.web.EXCHANGE_RATE_KEY", "test-key"),
        patch("src.core.tools.web.requests.get", return_value=mock_resp) as mock_get,
    ):
        res = get_conversion_rate.invoke({"base_currency": "usd", "target_currency": "eur"})

    assert res["status"] == "success"
    assert res["conversion_rate"] == 0.92
    mock_get.assert_called_once()
    assert "/pair/USD/EUR" in mock_get.call_args.kwargs["url"]


def test_web_search_traps_transient_errors() -> None:
    """Verify web_search returns structured fallback payload on network timeout."""
    with patch("src.core.tools.web.DDGS") as mock_ddgs:
        mock_ddgs.return_value.text.side_effect = TimeoutError("timed out")
        res = web_search.invoke({"search_query": "langgraph"})

    assert res["status"] == "error"
    assert "temporarily unavailable" in res["response"]
