"""Internal messages used by mailbox processors. Do not import or use."""

from typing import Literal, NewType, final

from expression import TaggedUnion, case, tag
from expression.system import AsyncDisposable

from .notification import Notification
from .types import AsyncObservable


Key = NewType("Key", int)


@final
@case
class SourceMsg[T]:
    tag: Literal["source"] = tag()
    source: Notification[T]


@final
@case
class OtherMsg[T]:
    tag: Literal["other"] = tag()
    other: Notification[T]


@final
@case
class DisposeMsg:
    tag: Literal["dispose"] = tag()


@final
@case
class DisposableMsg:
    tag: Literal["disposable"] = tag()
    disposable: AsyncDisposable


@final
@case
class InnerObservableMsg[T]:
    tag: Literal["inner_observable"] = tag()
    inner_observable: AsyncObservable[T]


@final
@case
class InnerCompletedMsg:
    tag: Literal["inner_completed"] = tag()
    inner_completed: Key


@final
@case
class CompletedMsg:
    tag: Literal["completed"] = tag()


type Msg[T] = TaggedUnion[
    SourceMsg[T] | OtherMsg[T] | DisposeMsg | DisposableMsg | InnerObservableMsg[T] | InnerCompletedMsg | CompletedMsg
]

__all__ = [
    "CompletedMsg",
    "DisposableMsg",
    "DisposeMsg",
    "InnerCompletedMsg",
    "InnerObservableMsg",
    "Key",
    "Msg",
    "OtherMsg",
    "SourceMsg",
]
