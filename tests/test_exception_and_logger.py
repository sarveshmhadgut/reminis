import sys

from src.exception import MyException
from src.logger import get_current_timestamp


def test_my_exception_outside_except_block() -> None:
    """MyException formats cleanly when constructed outside an active except block."""
    exc = MyException(ValueError("standalone error"), sys)
    assert "standalone error" in str(exc)


def test_my_exception_inside_except_block() -> None:
    """MyException includes filename and line number inside an active except block."""
    try:
        raise ValueError("inner error")
    except ValueError as err:
        exc = MyException(err, sys)

    assert "inner error" in str(exc)
    assert "line" in str(exc)


def test_get_current_timestamp_format() -> None:
    """get_current_timestamp returns a non-empty timestamp string."""
    ts = get_current_timestamp()
    assert isinstance(ts, str)
    assert len(ts) > 0
