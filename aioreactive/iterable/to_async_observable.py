from collections.abc import AsyncIterable

from aioreactive import AsyncObservable, AsyncRx


def to_async_observable[TSource](source: AsyncIterable[TSource]) -> AsyncObservable[TSource]:
    """Convert to async observable.

    Keyword Arguments:
    source: Async iterable to convert to async observable.

    Returns async observable
    """
    return AsyncRx.from_async_iterable(source)
