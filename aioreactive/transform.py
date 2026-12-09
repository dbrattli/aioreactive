from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, replace
from typing import Any

from expression.collections import seq
from expression.core import (
    NOTHING,
    MailboxProcessor,
    Option,
    Some,
    TailCall,
    TailCallResult,
    compose,
    pipe,
    tailrec_async,
)
from expression.system import AsyncDisposable

from .combine import merge_inner, zip_seq
from .msg import (
    CompletedMsg,
    DisposeMsg,
    InnerCompletedMsg,
    InnerObservableMsg,
    Key,
    Msg,
)
from .observables import AsyncAnonymousObservable, AsyncObservable
from .observers import AsyncAnonymousObserver, auto_detach_observer
from .types import AsyncObserver


def transform[TResult, TSource](
    anext: Callable[
        [
            Callable[
                [TResult],
                Awaitable[None],
            ],
            TSource,
        ],
        Awaitable[None],
    ],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    def _(source: AsyncObservable[TSource]) -> AsyncObservable[TResult]:
        async def subscribe_async(aobv: AsyncObserver[TResult]) -> AsyncDisposable:
            async def asend(value: TSource) -> None:
                return await anext(aobv.asend, value)

            obv: AsyncObserver[TSource] = AsyncAnonymousObserver(asend, aobv.athrow, aobv.aclose)
            sub = await source.subscribe_async(obv)
            return sub

        return AsyncAnonymousObservable(subscribe_async)

    return _


def map_async[TSource, TResult](
    amapper: Callable[[TSource], Awaitable[TResult]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    """Map async.

    Returns an observable sequence whose elements are the result of
    invoking the async mapper function on each element of the
    source.
    """

    async def handler(next: Callable[[TResult], Awaitable[None]], x: TSource) -> None:
        b = await amapper(x)
        await next(b)

    return transform(handler)


def starmap_async[TResult](
    amapper: Callable[..., Awaitable[TResult]],
) -> Callable[[AsyncObservable[Any]], AsyncObservable[TResult]]:
    """Map async spreading arguments to the async mapper.

    Returns an observable sequence whose elements are the result of
    invoking the async mapper function on each element of the
    source.
    """

    async def handler(next: Callable[[TResult], Awaitable[None]], args: Iterable[Any]) -> None:
        b = await amapper(*args)
        await next(b)

    return transform(handler)


def map[TSource, TResult](
    mapper: Callable[[TSource], TResult],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    """Map each element in the stream.

    Returns an observable sequence whose elements are the result of
    invoking the mapper function on each element of the source.
    """

    def handler(next: Callable[[TResult], Awaitable[None]], x: TSource) -> Awaitable[None]:
        return next(mapper(x))

    return transform(handler)


def starmap[TResult](mapper: Callable[..., TResult]) -> Callable[[AsyncObservable[Any]], AsyncObservable[TResult]]:
    """Map and spread the arguments to the mapper.

    Returns an observable sequence whose elements are the result of
    invoking the mapper function on each element of the source.
    """

    def handler(next: Callable[[TResult], Awaitable[None]], args: Iterable[Any]) -> Awaitable[None]:
        return next(mapper(*args))

    return transform(handler)


def mapi_async[TSource, TResult](
    mapper: Callable[[TSource, int], Awaitable[TResult]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    """Map with index async.

    Returns an observable sequence whose elements are the result of
    invoking the async mapper function by incorporating the element's
    index on each element of the source.
    """
    return compose(
        zip_seq(seq.infinite),
        starmap_async(mapper),
    )


def mapi[TSource, TResult](
    mapper: Callable[[TSource, int], TResult],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    """Map with index.

    Returns an observable sequence whose elements are the result of
    invoking the mapper function and incorporating the element's index
    on each element of the source.
    """
    return compose(
        zip_seq(seq.infinite),
        starmap(mapper),
    )


def flat_map[TSource, TResult](
    mapper: Callable[[TSource], AsyncObservable[TResult]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    """Flap map the observable sequence.

    Projects each element of an observable sequence into an observable
    sequence and merges the resulting observable sequences back into one
    observable sequence.

    Args:
        mapper: Function to transform each item in the stream.

    Returns:
        The result stream.
    """
    return compose(
        map(mapper),
        merge_inner(0),
    )


def flat_mapi[TSource, TResult](
    mapper: Callable[[TSource, int], AsyncObservable[TResult]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    """Flat map with index.

    Projects each element of an observable sequence into an observable
    sequence by incorporating the element's index on each element of the
    source. Merges the resulting observable sequences back into one
    observable sequence.


    Args:
        mapper: Function mapping each element and its index to an observable sequence.

    Returns:
        A function transforming an observable of TSource into an observable of TResult.
    """
    return compose(
        mapi(mapper),
        merge_inner(0),
    )


def flat_map_async[TSource, TResult](
    mapper: Callable[[TSource], Awaitable[AsyncObservable[TResult]]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    """Flap map async.

    Asynchronously projects each element of an observable sequence into
    an observable sequence and merges the resulting observable sequences
    back into one observable sequence.


    Args:
        mapper: Function to transform each item in the stream.

    Returns:
        A function transforming an observable of TSource into an observable of TResult.
    """
    return compose(
        map_async(mapper),
        merge_inner(0),
    )


def flat_mapi_async[TSource, TResult](
    mapper: Callable[[TSource, int], Awaitable[AsyncObservable[TResult]]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    """Flat map async with index.

    Asynchronously projects each element of an observable sequence into
    an observable sequence by incorporating the element's index on each
    element of the source. Merges the resulting observable sequences
    back into one observable sequence.

    Args:
        mapper: Function to transform each item in the stream.

    Returns:
        A function transforming an observable of TSource into an observable of TResult.
    """
    return compose(
        mapi_async(mapper),
        merge_inner(0),
    )


def concat_map[TSource, TResult](
    mapper: Callable[[TSource], AsyncObservable[TResult]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    return compose(
        map(mapper),
        merge_inner(1),
    )


@dataclass(frozen=True)
class _SwitchState:
    """State of the switch_latest message loop."""

    current: Option[AsyncDisposable] = NOTHING
    is_stopped: bool = False
    current_id: int = 0


async def _switch_on_inner_observable[T](
    xs: AsyncObservable[T],
    state: _SwitchState,
    subscribe: Callable[[AsyncObservable[T], int], Awaitable[AsyncDisposable]],
) -> _SwitchState:
    next_id = state.current_id + 1
    if isinstance(state.current, Some):
        await state.current.some.dispose_async()
    inner = await subscribe(xs, next_id)
    return replace(state, current=Some(inner), current_id=next_id)


async def _switch_on_inner_completed[T](idx: int, state: _SwitchState, safe_obv: AsyncObserver[T]) -> _SwitchState:
    if state.is_stopped and idx == state.current_id:
        await safe_obv.aclose()
        return replace(state, current=NOTHING, is_stopped=True)
    return state


async def _switch_on_completed[T](state: _SwitchState, safe_obv: AsyncObserver[T]) -> _SwitchState:
    if state.current.is_none():
        await safe_obv.aclose()
    return state


async def _switch_on_dispose(state: _SwitchState) -> _SwitchState:
    if isinstance(state.current, Some):
        await state.current.some.dispose_async()
    return replace(state, current=NOTHING, is_stopped=True)


def switch_latest[TSource](
    source: AsyncObservable[AsyncObservable[TSource]],
) -> AsyncObservable[TSource]:
    """Switch latest observable.

    Transforms an observable sequence of observable sequences into an
    observable sequence producing values only from the most recent
    observable sequence

    Args:
        source: The source observable of obsevables sequence.

    Returns:
        The transformed observable sequence.
    """

    async def subscribe_async(aobv: AsyncObserver[TSource]) -> AsyncDisposable:
        safe_obv, auto_detach = auto_detach_observer(aobv)

        async def worker(inbox: MailboxProcessor[Msg[TSource]]) -> None:
            def inner_observer(id: int) -> AsyncObserver[TSource]:
                async def aclose() -> None:
                    inbox.post(InnerCompletedMsg(Key(id)))

                return AsyncAnonymousObserver(safe_obv.asend, safe_obv.athrow, aclose)

            async def subscribe(xs: AsyncObservable[TSource], id: int) -> AsyncDisposable:
                return await xs.subscribe_async(inner_observer(id))

            @tailrec_async
            async def message_loop(state: _SwitchState) -> TailCallResult[None, [_SwitchState]]:
                cmd = await inbox.receive()

                match cmd:
                    case InnerObservableMsg(inner_observable=xs):
                        state = await _switch_on_inner_observable(xs, state, subscribe)
                    case InnerCompletedMsg(inner_completed=idx):
                        state = await _switch_on_inner_completed(idx, state, safe_obv)
                    case CompletedMsg():
                        state = await _switch_on_completed(state, safe_obv)
                    case DisposeMsg():
                        state = await _switch_on_dispose(state)
                    case _:
                        raise ValueError(f"Unknown message: {cmd}")

                return TailCall[_SwitchState](state)

            await message_loop(_SwitchState())

        inner_agent = MailboxProcessor.start(worker)

        async def asend(xs: AsyncObservable[TSource]) -> None:
            inner_agent.post(InnerObservableMsg(xs))

        async def aclose() -> None:
            inner_agent.post(CompletedMsg())

        _obv = AsyncAnonymousObserver(asend, safe_obv.athrow, aclose)
        dispose = await auto_detach(source.subscribe_async(_obv))

        async def cancel() -> None:
            await dispose.dispose_async()
            inner_agent.post(DisposeMsg())

        return AsyncDisposable.create(cancel)

    return AsyncAnonymousObservable(subscribe_async)


def flat_map_latest_async[TSource, TResult](
    mapper: Callable[[TSource], Awaitable[AsyncObservable[TResult]]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    """Flat map latest async.

    Asynchronosly transforms the items emitted by an source sequence
    into observable streams, and mirror those items emitted by the
    most-recently transformed observable sequence.

    Args:
        mapper: Async function mapping each element to an observable sequence.

    Returns:
        A function transforming an observable of TSource into an observable of TResult.
    """
    return compose(map_async(mapper), switch_latest)


def flat_map_latest[TSource, TResult](
    mapper: Callable[[TSource], AsyncObservable[TResult]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    """Flat map latest.

    Transforms the items emitted by an source sequence into observable
    streams, and mirror those items emitted by the most-recently
    transformed observable sequence.

    Args:
        mapper: Function mapping each element to an observable sequence.

    Returns:
        A function transforming an observable of TSource into an observable of TResult.
    """
    return compose(map(mapper), switch_latest)


def catch[TSource](
    handler: Callable[[Exception], AsyncObservable[TSource]],
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TSource]]:
    """Catch Exception.

    Returns an observable sequence containing the first sequence's
    elements, followed by the elements of the handler sequence in case
    an exception occurred.

    Args:
        handler: Exception handler.

    Returns:
        A new stream that replaces the original one.
    """

    def _catch(source: AsyncObservable[TSource]) -> AsyncObservable[TSource]:
        async def subscribe_async(aobv: AsyncObserver[TSource]) -> AsyncDisposable:
            disposable = AsyncDisposable.empty()

            async def action(source: AsyncObservable[TSource]) -> None:
                nonlocal disposable

                async def asend(value: TSource) -> None:
                    await aobv.asend(value)

                async def athrow(error: Exception) -> None:
                    next_source = handler(error)
                    await action(next_source)

                async def aclose() -> None:
                    await aobv.aclose()

                _obv = AsyncAnonymousObserver(asend, athrow, aclose)

                await disposable.dispose_async()
                subscription = await source.subscribe_async(_obv)
                disposable = subscription

            await action(source)

            return AsyncDisposable.create(disposable.dispose_async)

        return AsyncAnonymousObservable(subscribe_async)

    return _catch


def retry[TSource](
    retry_count: int,
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TSource]]:
    def _retry(source: AsyncObservable[TSource]) -> AsyncObservable[TSource]:
        async def subscribe_async(observer: AsyncObserver[TSource]) -> AsyncDisposable:
            # Each subscription gets its own retry count
            async def action(remaining: int, src: AsyncObservable[TSource]) -> AsyncDisposable:
                async def asend(value: TSource) -> None:
                    await observer.asend(value)

                async def athrow(error: Exception) -> None:
                    if not remaining:
                        await observer.athrow(error)
                    else:
                        # Retry with one less attempt
                        await action(remaining - 1, source)

                async def aclose() -> None:
                    await observer.aclose()

                _obv = AsyncAnonymousObserver(asend, athrow, aclose)
                return await src.subscribe_async(_obv)

            disposable = await action(retry_count, source)
            return AsyncDisposable.create(disposable.dispose_async)

        return AsyncAnonymousObservable(subscribe_async)

    return _retry


def _scan[TResult, TSource](
    accumulator: Callable[[TResult, TSource], Awaitable[TResult]],
    initial: TResult,
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    def _scan_operator(obs: AsyncObservable[TSource]) -> AsyncObservable[TResult]:
        async def subscribe_async(observer: AsyncObserver[TResult]) -> AsyncDisposable:
            disposable: AsyncDisposable = AsyncDisposable.empty()
            current: TResult = initial

            async def anext(value: TSource) -> None:
                nonlocal current

                try:
                    intermediate = await accumulator(current, value)
                except Exception as ex:
                    await observer.athrow(ex)
                else:
                    current = intermediate

                    await observer.asend(current)

            async def athrow(exception: Exception) -> None:
                await observer.athrow(exception)

            async def aclose() -> None:
                await observer.aclose()

            await disposable.dispose_async()
            disposable = await obs.subscribe_async(anext, athrow, aclose)

            return disposable

        return AsyncAnonymousObservable(subscribe_async)

    return _scan_operator


def scan[TResult, TSource](
    accumulator: Callable[[TResult, TSource], TResult],
    initial: TResult,
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    async def async_accumulator(state: TResult, current: TSource) -> TResult:
        return accumulator(state, current)

    return _scan(async_accumulator, initial)


def scan_async[TResult, TSource](
    accumulator: Callable[[TResult, TSource], Awaitable[TResult]],
    initial: TResult,
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    """Async version of the scan operator.

    Args:
        accumulator: An async accumulator function.
        initial: The initial state.

    Returns:
        The scan operator.
    """
    return _scan(accumulator, initial)


def reduce[TResult, TSource](
    accumulator: Callable[[TResult, TSource], TResult],
    initial: TResult,
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    async def _reduce(current: TResult, value: TSource) -> TResult:
        return accumulator(current, value)

    def _operator(Observable: AsyncObservable[TSource]) -> AsyncObservable[TResult]:
        return pipe(Observable, reduce_async(_reduce, initial))

    return _operator


def reduce_async[TResult, TSource](
    accumulator: Callable[[TResult, TSource], Awaitable[TResult]],
    initial: TResult,
) -> Callable[[AsyncObservable[TSource]], AsyncObservable[TResult]]:
    def _operator(source: AsyncObservable[TSource]) -> AsyncObservable[TResult]:
        from .filtering import take_last

        return pipe(source, scan_async(accumulator, initial), take_last(1))

    return _operator
