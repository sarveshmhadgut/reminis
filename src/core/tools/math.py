import sys
from typing import Any

from langchain_core.tools import tool
from sympy import Basic
from sympy.parsing.sympy_parser import parse_expr

from src.exception import MyException
from src.logger import logging

_DISALLOWED_EXPR_TOKENS: tuple[str, ...] = ("__", "import", "open", "eval", "exec", "lambda", ";")


@tool(name_or_callable="math_eval")
def math_eval(expression: str) -> dict[str, Any]:
    """
    Evaluates a mathematical expression using sympy.

    Args:
        expression (str): The mathematical expression to evaluate (e.g., '2 + 2').

    Returns:
        dict[str, Any]:
            - A dictionary containing the result of the evaluation.

    Raises:
        MyException: If the mathematical evaluation fails.
    """
    try:
        logging.info(f"Executing math_eval tool for {expression}...")

        if not expression.strip() or any(tok in expression for tok in _DISALLOWED_EXPR_TOKENS):
            raise ValueError("Invalid or unsafe mathematical expression.")

        res: Basic = parse_expr(expression)

        logging.info(f"Finished executing math_eval tool for {expression}.")
        return {
            "status": "success",
            "expression": expression,
            "result": str(res),
        }

    except Exception as e:
        logging.info(f"Failed to execute math_eval tool : {e}")
        raise MyException(e, sys) from e


__all__: list[str] = ["math_eval"]
