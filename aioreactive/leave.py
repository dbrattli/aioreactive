import asyncio
from collections.abc import AsyncIterable
from typing import Any

import reactivex
from expression.system.disposable import AsyncDisposable
from reactivex import Observable
from reactivex.abc import DisposableBase, ObserverBase, SchedulerBase
from reactivex.disposable import Disposable

from .observables import AsyncAnonymousObserver, AsyncIterableObservable, AsyncObservable


def to_async_iterable[TSource](source: AsyncObservable[TSource]) -> AsyncIterable[TSource]:
    """Convert async observable to async iterable.

    Args:
        source: The source observable.
        count: The number of elements to skip before returning the
            remaining values.

    Returns:
        A source stream that contains the values that occur
        after the specified index in the input source stream.
    """
    return AsyncIterableObservable(source)


def to_observable[TSource](source: AsyncObservable[TSource]) -> Observable[TSource]:
    """Convert async observable to observable."""
    tasks: set[asyncio.Task[Any]] = set()

    def subscribe(obv: ObserverBase[TSource], scheduler: SchedulerBase | None = None) -> DisposableBase:
        subscription: AsyncDisposable | None = None

        async def start() -> None:
            nonlocal subscription

            async def asend(value: TSource) -> None:
                obv.on_next(value)

            async def athrow(error: Exception) -> None:
                obv.on_error(error)

            async def aclose() -> None:
                obv.on_completed()

            subscription = await source.subscribe_async(AsyncAnonymousObserver(asend, athrow, aclose))
            tasks.remove(task)

        task = asyncio.create_task(start())
        tasks.add(task)
        task.add_done_callback(lambda _: tasks.remove(task))

        def dispose() -> None:
            if subscription:
                task = asyncio.create_task(subscription.dispose_async())
                tasks.add(task)

        return Disposable(dispose)

    return reactivex.create(subscribe)


# def to_iterable(source: AsyncObservable[TSource]) -> Iterable[TSource]:
#     """Convert async observable to iterable."""
#     return to_observable(source).to_iterable()
