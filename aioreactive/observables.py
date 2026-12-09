import logging
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable

from expression.system import AsyncDisposable

from .observers import AsyncAnonymousObserver, AsyncIteratorObserver
from .types import AsyncObservable, AsyncObserver, CloseAsync, SendAsync, ThrowAsync


log = logging.getLogger(__name__)


class AsyncAnonymousObservable[TSource](AsyncObservable[TSource]):
    """An anonymous AsyncObservable.

    Uses a custom subscribe method.
    """

    def __init__(self, subscribe: Callable[[AsyncObserver[TSource]], Awaitable[AsyncDisposable]]) -> None:
        self._subscribe = subscribe

    async def subscribe_async(
        self,
        send: SendAsync[TSource] | AsyncObserver[TSource] | None = None,
        throw: ThrowAsync | None = None,
        close: CloseAsync | None = None,
    ) -> AsyncDisposable:
        observer: AsyncObserver[TSource] = (
            send if isinstance(send, AsyncObserver) else AsyncAnonymousObserver(send, throw, close)
        )
        log.debug("AsyncAnonymousObservable:subscribe_async(%s)", self._subscribe)
        return await self._subscribe(observer)


class AsyncIterableObservable[TSource](AsyncIterable[TSource], AsyncObservable[TSource]):
    def __init__(self, source: AsyncObservable[TSource]) -> None:
        self._source = source

    async def subscribe_async(
        self,
        send: SendAsync[TSource] | AsyncObserver[TSource] | None = None,
        throw: ThrowAsync | None = None,
        close: CloseAsync | None = None,
    ) -> AsyncDisposable:
        observer: AsyncObserver[TSource] = (
            send if isinstance(send, AsyncObserver) else AsyncAnonymousObserver(send, throw, close)
        )
        return await self._source.subscribe_async(observer)

    def __aiter__(self) -> AsyncIterator[TSource]:
        """Iterate asynchronously.

        Transforms the async source to an async iterable. The source
        will await for the iterator to pick up the value before
        continuing to avoid queuing values.

        Returns:
            An async iterator.
        """
        return AsyncIteratorObserver(self)


__all__ = ["AsyncAnonymousObservable", "AsyncIterableObservable"]
