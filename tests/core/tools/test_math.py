import pytest

from src.core.tools.math import math_eval
from src.exception import MyException


def test_math_eval_returns_string_result() -> None:
    """Verify math_eval evaluates symbolic math and returns a string result."""
    res = math_eval.invoke({"expression": "2 + 3 * 4"})
    assert res["status"] == "success"
    assert res["result"] == "14"
    assert isinstance(res["result"], str)


def test_math_eval_rejects_unsafe_expression() -> None:
    """Verify math_eval blocks dunder/import expressions."""
    with pytest.raises(MyException):
        math_eval.invoke({"expression": "__import__('os').system('id')"})


def test_math_eval_rejects_nested_pow_and_large_factorial() -> None:
    """Verify math_eval blocks nested exponentiation and unbounded factorial."""
    with pytest.raises(MyException):
        math_eval.invoke({"expression": "2**2**3"})
    with pytest.raises(MyException):
        math_eval.invoke({"expression": "2**1001"})
    with pytest.raises(MyException):
        math_eval.invoke({"expression": "factorial(1001)"})
