import ast
import sys
from typing import Any

from langchain_core.tools import tool
from sympy import (
    Basic,
    E,
    Float,
    I,
    Integer,
    Rational,
    Symbol,
    ceiling,
    cos,
    exp,
    factorial,
    floor,
    log,
    oo,
    pi,
    sin,
    sqrt,
    tan,
)
from sympy.parsing.sympy_parser import parse_expr

from src.exception import MyException
from src.logger import logging

_MAX_EXPR_LENGTH: int = 500
_ALLOWED_NAMES: dict[str, Any] = {
    "pi": pi,
    "e": E,
    "E": E,
    "I": I,
    "oo": oo,
    "sin": sin,
    "cos": cos,
    "tan": tan,
    "sqrt": sqrt,
    "log": log,
    "exp": exp,
    "abs": abs,
    "factorial": factorial,
    "floor": floor,
    "ceiling": ceiling,
}
_ALLOWED_AST_NODES: tuple[type[ast.AST], ...] = (
    ast.Expression,
    ast.Constant,
    ast.BinOp,
    ast.UnaryOp,
    ast.Call,
    ast.Name,
    ast.Load,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.UAdd,
    ast.USub,
)


def _validate_math_ast(expression: str) -> None:
    """Validate that an expression AST contains only safe math operations."""
    if not expression.strip() or len(expression) > _MAX_EXPR_LENGTH:
        raise ValueError("Invalid or overly long mathematical expression.")

    tree: ast.Expression = ast.parse(expression, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_AST_NODES):
            raise ValueError(f"Disallowed syntax in mathematical expression: {type(node).__name__}")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float, complex)):
            raise ValueError("Only numeric constants are allowed.")
        if isinstance(node, ast.Name) and node.id not in _ALLOWED_NAMES:
            raise ValueError(f"Disallowed identifier: {node.id}")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            if isinstance(node.right, ast.BinOp) and isinstance(node.right.op, ast.Pow):
                raise ValueError("Nested exponentiation is not allowed.")
            if isinstance(node.right, ast.Constant) and isinstance(node.right.value, (int, float)):
                if abs(node.right.value) > 1000:
                    raise ValueError("Exponent exceeds safe bounds.")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_NAMES:
                raise ValueError("Only whitelisted math functions may be called.")
            if node.keywords:
                raise ValueError("Keyword arguments are not allowed in math expressions.")
            if node.func.id == "factorial" and node.args:
                arg0 = node.args[0]
                if not isinstance(arg0, ast.Constant) or not isinstance(arg0.value, int) or not 0 <= arg0.value <= 1000:
                    raise ValueError("factorial argument must be an integer between 0 and 1000.")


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
        logging.info("Executing math_eval tool...")

        _validate_math_ast(expression)
        res: Basic = parse_expr(
            expression,
            local_dict=_ALLOWED_NAMES,
            global_dict={
                "__builtins__": {},
                "Integer": Integer,
                "Float": Float,
                "Rational": Rational,
                "Symbol": Symbol,
            },
        )

        logging.info("Finished executing math_eval tool.")
        return {
            "status": "success",
            "expression": expression,
            "result": str(res),
        }

    except Exception as e:
        logging.info(f"Failed to execute math_eval tool : {e}")
        raise MyException(e, sys) from e


__all__: list[str] = ["math_eval"]
