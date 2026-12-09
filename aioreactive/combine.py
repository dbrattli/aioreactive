import dataclasses
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any, Generic, NoReturn, TypeVar

from expression import curry_flip
from expression.collections import Block, Map, block, map
from expression.core import (
    NOTHING,
    MailboxProcessor,
    Option,
    Some,
    TailCall,
    TailCallResult,
    pipe,
    tailrec_async,
)
from expression.system import AsyncDisposable

from .create import of_seq
from .msg import (
    CompletedMsg,
    DisposeMsg,
    InnerCompletedMsg,
    InnerObservableMsg,
    Key,
    Msg,
    OtherMsg,
    SourceMsg,
)
from .notification import Notification, OnError, OnNext
from .observables import AsyncAnonymousObservable
from .observers import (
    AsyncAnonymousObserver,
    AsyncNotificationObserver,
    auto_detach_observer,
)
from .types import AsyncObservable, AsyncObserver


_TSource = TypeVar("_TSource")
_TOther = TypeVar("_TOther")


log = logging.getLogger(__name__)


@dataclass
class Model(Generic[_TSource]):
    subscriptions: Map[Key, AsyncDisposable]
    queue: Block[AsyncObservable[_TSource]]
    is_stopped: bool
    key: Key

    @staticmethod
    def initial(*, is_stopped: bool = False) -> "Model[_TSource]":
        """Return a model without subscriptions or queued observables."""
        return Model(subscriptions=map.empty, queue=block.empty, is_stopped=is_stopped, key=Key(0))

    def replace(self, **changes: Any) -> "Model[_TSource]":
        """Return a new model."""
        return dataclasses.replace(self, **changes)


type _Subscribe[T] = Callable[[AsyncObservable[T], Key], Awaitable[AsyncDisposable]]


async def _merge_on_inner_observable[T](
    xs: AsyncObservable[T], model: Model[T], max_concurrent: int, subscribe: _Subscribe[T]
) -> Model[T]:
    if max_concurrent == 0 or len(model.subscriptions) < max_concurrent:
        inner = await subscribe(xs, model.key)
        return model.replace(
            subscriptions=model.subscriptions.add(model.key, inner),
            key=Key(model.key + 1),
        )
    lst = Block[AsyncObservable[T]].singleton(xs)
    return model.replace(queue=model.queue.append(lst))


async def _merge_on_inner_completed[T](
    key: Key, model: Model[T], safe_obv: AsyncObserver[T], subscribe: _Subscribe[T]
) -> Model[T]:
    subscriptions = model.subscriptions.remove(key)
    if len(model.queue):
        inner = await subscribe(model.queue[0], model.key)
        return model.replace(
            subscriptions=subscriptions.add(model.key, inner),
            key=Key(model.key + 1),
            queue=model.queue.tail(),
        )
    if len(subscriptions):
        return model.replace(subscriptions=subscriptions)
    if model.is_stopped:
        await safe_obv.aclose()
    return model.replace(subscriptions=map.empty)


async def _merge_on_completed[T](model: Model[T], safe_obv: AsyncObserver[T]) -> Model[T]:
    if not model.subscriptions:
        log.debug("merge_inner: closing!")
        await safe_obv.aclose()
    return model.replace(is_stopped=True)


async def _merge_on_dispose[T](model: Model[T]) -> Model[T]:
    for dispose in model.subscriptions.values():
        await dispose.dispose_async()
    return Model[T].initial(is_stopped=True)


async def _merge_update[T](
    msg: Msg[T],
    model: Model[T],
    max_concurrent: int,
    safe_obv: AsyncObserver[T],
    subscribe: _Subscribe[T],
) -> Model[T]:
    match msg:
        case InnerObservableMsg(inner_observable=xs):
            return await _merge_on_inner_observable(xs, model, max_concurrent, subscribe)
        case InnerCompletedMsg(inner_completed=key):
            return await _merge_on_inner_completed(key, model, safe_obv, subscribe)
        case CompletedMsg():
            return await _merge_on_completed(model, safe_obv)
        case _:
            return await _merge_on_dispose(model)


def merge_inner(
    max_concurrent: int = 0,
) -> Callable[[AsyncObservable[AsyncObservable[_TSource]]], AsyncObservable[_TSource]]:
    def _(
        source: AsyncObservable[AsyncObservable[_TSource]],
    ) -> AsyncObservable[_TSource]:
        async def subscribe_async(aobv: AsyncObserver[_TSource]) -> AsyncDisposable:
            safe_obv, auto_detach = auto_detach_observer(aobv)

            async def worker(inbox: MailboxProcessor[Msg[Any]]) -> None:
                def inner_observer(key: Key) -> AsyncObserver[_TSource]:
                    async def aclose() -> None:
                        inbox.post(InnerCompletedMsg(key))

                    return AsyncAnonymousObserver(safe_obv.asend, safe_obv.athrow, aclose)

                async def subscribe(xs: AsyncObservable[_TSource], key: Key) -> AsyncDisposable:
                    return await xs.subscribe_async(inner_observer(key))

                model = Model[_TSource].initial()
                while not (model.is_stopped and not model.subscriptions):
                    msg = await inbox.receive()
                    model = await _merge_update(msg, model, max_concurrent, safe_obv, subscribe)

            agent = MailboxProcessor.start(worker)

            async def asend(xs: AsyncObservable[_TSource]) -> None:
                log.debug("merge_inner:asend(%s)", xs)
                agent.post(InnerObservableMsg(xs))

            async def athrow(error: Exception) -> None:
                await safe_obv.athrow(error)
                agent.post(DisposeMsg())

            async def aclose() -> None:
                agent.post(CompletedMsg())

            obv = AsyncAnonymousObserver(asend, athrow, aclose)
            dispose = await auto_detach(source.subscribe_async(obv))

            async def cancel() -> None:
                await dispose.dispose_async()
                agent.post(DisposeMsg())

            return AsyncDisposable.create(cancel)

        return AsyncAnonymousObservable(subscribe_async)

    return _


def concat_seq(
    sources: Iterable[AsyncObservable[_TSource]],
) -> AsyncObservable[_TSource]:
    """Concatenate sequences.

    Returns an observable sequence that contains the elements of each
    given sequences, in sequential order.
    """
    return pipe(
        of_seq(sources),
        merge_inner(1),
    )


@curry_flip(1)
def combine_latest(
    source: AsyncObservable[_TSource], other: AsyncObservable[_TOther]
) -> AsyncObservable[tuple[_TSource, _TOther]]:
    """Combine latest values.

    Merges the specified observable sequences into one observable
    sequence by combining elements of the sources into tuples. Returns
    an observable sequence containing the combined results.

    Args:
        source: The first observable to combine.
        other: The other observable to combine with.

    Returns:
        A partially applied stream that takes the source observable and
        returns the combined observable.
    """

    async def subscribe_async(aobv: AsyncObserver[tuple[_TSource, _TOther]]) -> AsyncDisposable:
        safe_obv, auto_detach = auto_detach_observer(aobv)

        async def worker(inbox: MailboxProcessor[Msg[Any]]) -> None:
            @tailrec_async
            async def message_loop(
                source_value: Option[_TSource], other_value: Option[_TOther]
            ) -> "TailCallResult[NoReturn, [Option[_TSource], Option[_TOther]]]":
                cn = await inbox.receive()

                async def get_value(n: Notification[Any]) -> Option[Any]:
                    match n:
                        case OnNext(value=value):
                            return Some(value)
                        case OnError(exception=err):
                            await safe_obv.athrow(err)
                        case _:
                            await safe_obv.aclose()
                    return NOTHING

                match cn:
                    case SourceMsg(source=value):
                        source_value = await get_value(value)

                    case OtherMsg(other=value):
                        other_value = await get_value(value)
                    case _:
                        raise ValueError(f"Unexpected message: {cn}")

                def binder(s: _TSource) -> Option[tuple[_TSource, _TOther]]:
                    def mapper(o: _TOther) -> tuple[_TSource, _TOther]:
                        return (s, o)

                    return other_value.map(mapper)

                combined = source_value.bind(binder)
                if isinstance(combined, Some):
                    await safe_obv.asend(combined.some)

                return TailCall[Option[_TSource], Option[_TOther]](source_value, other_value)

            await message_loop(NOTHING, NOTHING)

        agent = MailboxProcessor.start(worker)

        async def obv_fn1(n: Notification[_TSource]) -> None:
            agent.post(SourceMsg(n))

        async def obv_fn2(n: Notification[_TOther]) -> None:
            agent.post(OtherMsg(n))

        obv1: AsyncObserver[_TSource] = AsyncNotificationObserver(obv_fn1)
        obv2: AsyncObserver[_TOther] = AsyncNotificationObserver(obv_fn2)
        dispose1 = await pipe(obv1, source.subscribe_async, auto_detach)
        dispose2 = await pipe(obv2, other.subscribe_async, auto_detach)

        return AsyncDisposable.composite(dispose1, dispose2)

    return AsyncAnonymousObservable(subscribe_async)


@curry_flip(1)
def with_latest_from(
    source: AsyncObservable[_TSource], other: AsyncObservable[_TOther]
) -> AsyncObservable[tuple[_TSource, _TOther]]:
    """With latest from.

    Merges the specified observable sequences into one observable
    sequence by combining the values into tuples only when the first
    observable sequence produces an element. Returns the combined
    observable sequence.

    Args:
        source: The first observable to combine.
        other (AsyncObservable[TOther]): The other observable to merge
            with.

    Returns:
        The merged observable.
    """

    async def subscribe_async(aobv: AsyncObserver[tuple[_TSource, _TOther]]) -> AsyncDisposable:
        safe_obv, auto_detach = auto_detach_observer(aobv)

        async def worker(inbox: MailboxProcessor[Msg[Any]]) -> None:
            @tailrec_async
            async def message_loop(
                latest: Option[_TOther],
            ) -> "TailCallResult[NoReturn, [Option[_TOther]]]":
                cn = await inbox.receive()

                async def get_value(n: Notification[Any]) -> Option[Any]:
                    match n:
                        case OnNext(value=value):
                            return Some(value)

                        case OnError(exception=err):
                            await safe_obv.athrow(err)

                        case _:
                            await safe_obv.aclose()
                    return NOTHING

                source_value = NOTHING
                match cn:
                    case SourceMsg(source=value):
                        source_value = await get_value(value)
                    case OtherMsg(other=value):
                        latest = await get_value(value)
                    case _:
                        raise ValueError(f"Unexpected message: {cn}")

                def binder(s: _TSource) -> Option[tuple[_TSource, _TOther]]:
                    def mapper(o: _TOther) -> tuple[_TSource, _TOther]:
                        return (s, o)

                    return latest.map(mapper)

                combined = source_value.bind(binder)
                if isinstance(combined, Some):
                    await safe_obv.asend(combined.some)

                return TailCall[Option[_TOther]](latest)

            await message_loop(NOTHING)

        agent = MailboxProcessor.start(worker)

        async def obv_fn1(n: Notification[_TSource]) -> None:
            agent.post(SourceMsg(n))

        async def obv_fn2(n: Notification[_TOther]) -> None:
            agent.post(OtherMsg(n))

        obv1: AsyncObserver[_TSource] = AsyncNotificationObserver(obv_fn1)
        obv2: AsyncObserver[_TOther] = AsyncNotificationObserver(obv_fn2)
        dispose1 = await pipe(obv1, source.subscribe_async, auto_detach)
        dispose2 = await pipe(obv2, other.subscribe_async, auto_detach)
        return AsyncDisposable.composite(dispose1, dispose2)

    return AsyncAnonymousObservable(subscribe_async)


@curry_flip(1)
def zip_seq(
    source: AsyncObservable[_TSource], sequence: Iterable[_TOther]
) -> AsyncObservable[tuple[_TSource, _TOther]]:
    async def subscribe_async(aobv: AsyncObserver[tuple[_TSource, _TOther]]) -> AsyncDisposable:
        safe_obv, auto_detach = auto_detach_observer(aobv)

        enumerator = iter(sequence)

        async def asend(x: _TSource) -> None:
            try:
                try:
                    n = next(enumerator)
                    await safe_obv.asend((x, n))
                except StopIteration:
                    await safe_obv.aclose()
            except Exception as ex:
                await safe_obv.athrow(ex)

        async def athrow(ex: Exception) -> None:
            await safe_obv.athrow(ex)

        async def aclose() -> None:
            await safe_obv.aclose()

        return await pipe(
            AsyncAnonymousObserver(asend, athrow, aclose),
            source.subscribe_async,
            auto_detach,
        )

    return AsyncAnonymousObservable(subscribe_async)
