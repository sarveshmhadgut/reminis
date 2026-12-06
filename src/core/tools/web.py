import os
import re
import sys
from typing import Any

import requests
from ddgs import DDGS
from langchain_core.tools import tool

from src.exception import MyException
from src.logger import logging

EXCHANGE_RATE_KEY: str | None = os.getenv("EXCHANGE_RATE_KEY")


@tool(name_or_callable="web_search")
def web_search(search_query: str) -> dict[str, Any]:
    """
    Search the web for information related to a query.

    Args:
        search_query (str): The search query to look up on the web.

    Returns:
        dict[str, Any]:
            - A dictionary containing the search results.

    Raises:
        MyException: If the web search process fails.
    """
    try:
        logging.info(f"Executing web_search tool for {search_query}...")

        res: list[dict[str, Any]] = list(DDGS().text(search_query, max_results=5))

        logging.info(f"Finished executing web_search tool for {search_query}.")
        return {
            "status": "success",
            "query": search_query,
            "response": res,
        }

    except (TimeoutError, ConnectionError, OSError) as e:
        logging.info(f"Transient error in web_search tool: {e}")
        return {
            "status": "error",
            "query": search_query,
            "response": f"Web search temporarily unavailable: {e}",
        }

    except Exception as e:
        logging.info(f"Failed to execute web_search tool : {e}")
        raise MyException(e, sys) from e


@tool(name_or_callable="get_conversion_rate")
def get_conversion_rate(base_currency: str, target_currency: str) -> dict[str, Any]:
    """
    Fetches real-time, up-to-date currency exchange rates for a currency pair.

    Args:
        base_currency (str): The currency to convert from (e.g., 'USD').
        target_currency (str): The currency to convert to (e.g., 'EUR').

    Returns:
        dict[str, Any]:
            - A dictionary containing the exchange rate data or an error message.

    Raises:
        MyException: If the API request fails or the key is missing.
    """
    try:
        logging.info(f"Executing get_conversion_rate tool for {base_currency} -> {target_currency}...")
        if not EXCHANGE_RATE_KEY:
            raise ValueError("EXCHANGE_RATE_KEY not found")

        base_code: str = base_currency.strip().upper()
        target_code: str = target_currency.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", base_code) or not re.fullmatch(r"[A-Z]{3}", target_code):
            raise ValueError("Currency codes must be 3-letter ISO 4217 codes (e.g., 'USD', 'EUR').")

        URL: str = f"https://v6.exchangerate-api.com/v6/{EXCHANGE_RATE_KEY}/pair/{base_code}/{target_code}"

        res: requests.Response = requests.get(url=URL, timeout=10)
        res.raise_for_status()

        data: dict[str, Any] = res.json()
        if data.get("result") != "success":
            raise ValueError(data.get("error-type", "Unknown API error"))

        logging.info(f"Finished executing get_conversion_rate tool for {base_currency} -> {target_currency}.")
        return {
            "status": "success",
            "base_currency": base_code,
            "target_currency": target_code,
            "conversion_rate": data.get("conversion_rate"),
        }

    except (requests.RequestException, TimeoutError) as e:
        error_type: str = type(e).__name__
        logging.info(f"Transient network error in get_conversion_rate tool: {error_type}")
        return {
            "status": "error",
            "base_currency": base_currency,
            "target_currency": target_currency,
            "error": f"Exchange rate lookup temporarily unavailable ({error_type}).",
        }

    except Exception as e:
        logging.info(f"Failed to execute get_conversion_rate tool : {e}")
        raise MyException(e, sys) from e


__all__: list[str] = ["get_conversion_rate", "web_search"]
