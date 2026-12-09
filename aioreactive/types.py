from abc import abstractmethod
from collections.abc import Awaitable, Callable
from typing import Protocol

from expression.system import AsyncDisposable


type SendAsync[T] = Callable[[T], Awaitable[None]]
type ThrowAsync = Callable[[Exception], Awaitable[None]]
type CloseAsync = Callable[[], Awaitable[None]]


class AsyncObserver[T]:
    """An asynchronous observable."""

    __slots__ = ()

    @abstractmethod
    async def asend(self, value: T) -> None:
        raise NotImplementedError

    @abstractmethod
    async def athrow(self, error: Exception) -> None:
        raise NotImplementedError

    @abstractmethod
    async def aclose(self) -> None:
        raise NotImplementedError


class AsyncObservable[T]:
    __slots__ = ()

    @abstractmethod
    async def subscribe_async(
        self,
        send: SendAsync[T] | AsyncObserver[T] | None = None,
        throw: ThrowAsync | None = None,
        close: CloseAsync | None = None,
    ) -> AsyncDisposable:
        raise NotImplementedError


class Flatten(Protocol):
    """Flatten protocol.

    A zipping projetion is a function that projects from one observable to a zipped, i.e:

    `AsyncObservable[AsyncObservable[TSource]]) -> AsyncObservable[Tuple[TSource, TResult]]`
    """

    def __call__[TSource](self, __source: AsyncObservable[AsyncObservable[TSource]]) -> AsyncObservable[TSource]:
        raise NotImplementedError


__all__ = ["AsyncObservable", "AsyncObserver"]
