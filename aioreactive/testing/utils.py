from typing import Any


_MILLISECOND_RELATIVE_TOLERANCE = 0.005


def ca(value: float) -> Any:
    """Approx with millisecond accuracy."""
    from pytest import approx  # type: ignore

    return approx(value, rel=_MILLISECOND_RELATIVE_TOLERANCE)  # type: ignore


__all__ = ["ca"]
