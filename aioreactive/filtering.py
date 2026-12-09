from collections.abc import Awaitable, Callable, Iterable
from typing import Any, NoReturn

from expression.collections import seq
from expression.core import (
    MailboxProcessor,
    Option,
    Some,
    TailCall,
    TailCallResult,
    aiotools,
    compose,
    pipe,
    tailrec_async,
)
from expression.system.disposable import AsyncDisposable

from .combine import zip_seq
from .notification import Notification, OnCompleted, OnError, OnNext
from .observables import AsyncAnonymousObservable
from .observers import (
    AsyncAnonymousObserver,
    AsyncNotificationObserver,
    auto_detach_observer,
)
from .transform import map, transform
from .types import AsyncObservable, AsyncObserver


def choose_async[TSource, TResult](
    chooser: Callable[[TSource], Awaitable[Option[TResult]]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    async def handler(next: Callable[[TResult], Awaitable[None]], xs: TSource) -> None:
        result = await chooser(xs)
        if isinstance(result, Some):
            await next(result.some)

    return transform(handler)


def choose[TSource, TResult](
    chooser: Callable[[TSource], Option[TResult]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    def handler(next: Callable[[TResult], Awaitable[None]], xs: TSource) -> Awaitable[None]:
        result = chooser(xs)
        if isinstance(result, Some):
            return next(result.some)
        return aiotools.empty()

    return transform(handler)


def filter_async[TSource](
    predicate: Callable[[TSource], Awaitable[bool]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TSource]]:
    """Filter async.

    Filters the elements of an observable sequence based on an async
    predicate. Returns an observable sequence that contains elements
    from the input sequence that satisfy the condition.

    Args:
        predicate: Async function that tests each element for a condition.

    Returns:
        A function transforming an observable into the resulting observable of the same type.
    """

    async def handler(next: Callable[[TSource], Awaitable[None]], x: TSource) -> None:
        if await predicate(x):
            return await next(x)

    return transform(handler)


def filter[TSource](
    predicate: Callable[[TSource], bool],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TSource]]:
    def handler(next: Callable[[TSource], Awaitable[None]], x: TSource) -> Awaitable[None]:
        if predicate(x):
            return next(x)
        return aiotools.empty()

    return transform(handler)


def starfilter(predicate: Callable[..., bool]) -> Callable[[AsyncObservable[Any]], AsyncObservable[Any]]:
    """Filter and spread the arguments to the predicate.

    Filters the elements of an observable sequence based on a predicate.

    Returns:
        An observable sequence that contains elements from the input
        sequence that satisfy the condition.
    """

    def handler(next: Callable[[Iterable[Any]], Awaitable[None]], args: Iterable[Any]) -> Awaitable[None]:
        if predicate(*args):
            return next(args)
        return aiotools.empty()

    return transform(handler)


def filteri[TSource](
    predicate: Callable[[TSource, int], bool],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TSource]]:
    ret = compose(
        zip_seq(seq.infinite),
        starfilter(predicate),
        map(seq.head),
    )
    return ret


async def _forward_if_distinct[T](n: Notification[T], latest: Notification[T], safe_obv: AsyncObserver[T]) -> None:
    """Forward `n` to the observer unless it repeats the `latest` notification."""
    match n:
        case OnNext(value=x):
            if n != latest:
                try:
                    await safe_obv.asend(x)
                except Exception as ex:
                    await safe_obv.athrow(ex)
        case OnError(exception=err):
            await safe_obv.athrow(err)
        case _:
            await safe_obv.aclose()


def distinct_until_changed[TSource](
    source: AsyncObservable[TSource],
) -> AsyncObservable[TSource]:
    """Distinct until changed.

    Return an observable sequence only containing the distinct
    contiguous elements from the source sequence.

    Args:
        source: The source observable sequence.

    Returns:
        Async observable with only contiguous distinct elements.
    """

    async def subscribe_async(aobv: AsyncObserver[TSource]) -> AsyncDisposable:
        safe_obv, auto_detach = auto_detach_observer(aobv)

        async def worker(inbox: MailboxProcessor[Notification[TSource]]) -> None:
            @tailrec_async
            async def message_loop(
                latest: Notification[TSource],
            ) -> TailCallResult[NoReturn, [Notification[TSource]]]:
                n = await inbox.receive()
                await _forward_if_distinct(n, latest, safe_obv)
                return TailCall[Notification[TSource]](n)

            await message_loop(OnCompleted())

        agent = MailboxProcessor.start(worker)

        async def notification(n: Notification[TSource]) -> None:
            agent.post(n)

        obv: AsyncObserver[TSource] = AsyncNotificationObserver(notification)
        return await pipe(obv, source.subscribe_async, auto_detach)

    return AsyncAnonymousObservable(subscribe_async)


def skip[TSource](
    count: int,
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TSource]]:
    """Skip items from observable sequence.

    Bypasses a specified number of elements in an observable sequence
    and then returns the remaining elements.

    Args:
        count: Number of elements to skip.

    Returns:
        A function transforming an observable into the resulting observable of the same type.
    """

    def _skip(source: AsyncObservable[TSource]) -> AsyncObservable[TSource]:
        async def subscribe_async(obvAsync: AsyncObserver[TSource]) -> AsyncDisposable:
            safe_obv, auto_detach = auto_detach_observer(obvAsync)

            remaining = count

            async def asend(value: TSource) -> None:
                nonlocal remaining
                if remaining <= 0:
                    await safe_obv.asend(value)
                else:
                    remaining -= 1

            obv = AsyncAnonymousObserver(asend, safe_obv.athrow, safe_obv.aclose)
            return await pipe(obv, source.subscribe_async, auto_detach)

        return AsyncAnonymousObservable(subscribe_async)

    return _skip


def skip_last[TSource](
    count: int,
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TSource]]:
    def _skip_last(source: AsyncObservable[TSource]) -> AsyncObservable[TSource]:
        async def subscribe_async(observer: AsyncObserver[TSource]) -> AsyncDisposable:
            safe_obv, auto_detach = auto_detach_observer(observer)

            q: list[TSource] = []

            async def asend(value: TSource) -> None:
                front: TSource | None = None
                q.append(value)
                if len(q) > count:
                    front = q.pop(0)

                if front is not None:
                    await safe_obv.asend(front)

            obv = AsyncAnonymousObserver(asend, safe_obv.athrow, safe_obv.aclose)
            return await pipe(obv, source.subscribe_async, auto_detach)

        return AsyncAnonymousObservable(subscribe_async)

    return _skip_last


def take[TSource](
    count: int,
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TSource]]:
    if count < 0:
        raise ValueError("Count cannot be negative.")

    def _take(source: AsyncObservable[TSource]) -> AsyncObservable[TSource]:
        async def subscribe_async(obvAsync: AsyncObserver[TSource]) -> AsyncDisposable:
            safe_obv, auto_detach = auto_detach_observer(obvAsync)

            remaining = count

            async def asend(value: TSource) -> None:
                nonlocal remaining

                if remaining > 0:
                    remaining -= 1
                    await safe_obv.asend(value)
                    if not remaining:
                        await safe_obv.aclose()

            obv = AsyncAnonymousObserver(asend, safe_obv.athrow, safe_obv.aclose)
            return await pipe(obv, source.subscribe_async, auto_detach)

        return AsyncAnonymousObservable(subscribe_async)

    return _take


def take_last[TSource](
    count: int,
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TSource]]:
    """Take last elements from stream.

    Returns a specified number of contiguous elements from the end of an
    observable sequence.

    Args:
        count: Number of elements to take.

    Returns:
        A function transforming an observable into the resulting observable of the same type.
    """

    def _take_last(source: AsyncObservable[TSource]) -> AsyncObservable[TSource]:
        async def subscribe_async(aobv: AsyncObserver[TSource]) -> AsyncDisposable:
            safe_obv, auto_detach = auto_detach_observer(aobv)
            queue: list[TSource] = []

            async def asend(value: TSource) -> None:
                queue.append(value)
                if len(queue) > count:
                    queue.pop(0)

            async def aclose() -> None:
                for item in queue:
                    await safe_obv.asend(item)
                await safe_obv.aclose()

            obv = AsyncAnonymousObserver(asend, safe_obv.athrow, aclose)
            return await pipe(obv, source.subscribe_async, auto_detach)

        return AsyncAnonymousObservable(subscribe_async)

    return _take_last


def take_until[TSource](
    other: AsyncObservable[Any],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TSource]]:
    """Take elements until other.

    Returns the values from the source observable sequence until the
    other observable sequence produces a value.

    Args:
        other: The other async observable

    Returns:
        A function transforming an observable into the resulting observable of the same type.
    """

    def _take_until(source: AsyncObservable[TSource]) -> AsyncObservable[TSource]:
        async def subscribe_async(aobv: AsyncObserver[TSource]) -> AsyncDisposable:
            safe_obv, auto_detach = auto_detach_observer(aobv)

            async def asend(value: TSource) -> None:
                await safe_obv.aclose()

            obv = AsyncAnonymousObserver(asend, safe_obv.athrow)
            sub2 = await pipe(obv, other.subscribe_async)
            sub1 = await pipe(safe_obv, source.subscribe_async, auto_detach)

            return AsyncDisposable.composite(sub1, sub2)

        return AsyncAnonymousObservable(subscribe_async)

    return _take_until


def _slice_start[TSource](source: AsyncObservable[TSource], start: int | None) -> AsyncObservable[TSource]:
    if start is None:
        return source
    if start < 0:
        return pipe(source, take_last(abs(start)))
    return pipe(source, skip(start))


def _slice_stop[TSource](
    source: AsyncObservable[TSource], start: int | None, stop: int | None
) -> AsyncObservable[TSource]:
    if stop is None:
        return source
    if stop > 0:
        return pipe(source, take(stop - (start or 0)))
    return pipe(source, skip_last(abs(stop)))


def _slice_step[TSource](source: AsyncObservable[TSource], step: int) -> AsyncObservable[TSource]:
    if step < 0:
        # Reversing streams is not supported
        raise TypeError("Negative step not supported.")
    if step > 1:
        return pipe(source, filteri(lambda _, i: i % step == 0))
    return source


def slice[TSource](
    start: int | None = None, stop: int | None = None, step: int = 1
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TSource]]:
    """Slices the given source stream.

    It is basically a wrapper around skip(), skip_last(), take(),
    take_last() and filter().
    This marble diagram helps you remember how slices works with
    streams. Positive numbers is relative to the start of the events,
    while negative numbers are relative to the end (on_completed) of the
    stream.

    ```
     r---e---a---c---t---i---v---e---|
     0   1   2   3   4   5   6   7   8
    -8  -7  -6  -5  -4  -3  -2  -1
    ```

    Example:
    >>> result = slice(1, 10, source)
    >>> result = slice(1, -2, source)
    >>> result = slice(1, -1, 2, source)

    Args:
        start: Number of elements to skip of take last
        stop: Last element to take of skip last
        step: Takes every step element. Must be larger than zero

    Returns:
        A sliced source stream.
    """

    def _slice(source: AsyncObservable[TSource]) -> AsyncObservable[TSource]:
        return _slice_step(_slice_stop(_slice_start(source, start), start, stop), step)

    return _slice
