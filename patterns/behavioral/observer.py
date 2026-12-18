"""OBSERVER — EventBus and its subscribers.

Problem: after a transfer the old code created notifications, rewards and
logs inline in six different routes. Adding a new reaction (e.g. an audit log)
meant editing every route.

Solution: the Facade publishes one domain event ("transaction.completed",
"transaction.blocked", ...). Subscribers react independently; the publisher
does not know who listens. New reaction = new observer, no route changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from patterns.tracer import PatternTrace


@dataclass
class DomainEvent:
    name: str  # e.g. "transaction.completed"
    user: Any  # the account the event is about
    payload: dict[str, Any] = field(default_factory=dict)


class Observer(ABC):
    name = "Observer"

    @abstractmethod
    def update(self, event: DomainEvent) -> None: ...


class EventBus:
    """Subject. Keeps subscribers per event name; '*' means every event."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Observer]] = defaultdict(list)

    def subscribe(self, event_name: str, observer: Observer) -> None:
        if observer not in self._subscribers[event_name]:
            self._subscribers[event_name].append(observer)

    def unsubscribe(self, event_name: str, observer: Observer) -> None:
        if observer in self._subscribers[event_name]:
            self._subscribers[event_name].remove(observer)

    def subscribers_of(self, event_name: str) -> list[Observer]:
        return [*self._subscribers.get(event_name, []), *self._subscribers.get("*", [])]

    def publish(self, event: DomainEvent) -> int:
        observers = self.subscribers_of(event.name)
        PatternTrace.record(
            "Observer",
            "EventBus",
            f"событие «{event.name}» → {len(observers)} подписчика: "
            + ", ".join(o.name for o in observers),
        )
        for observer in observers:
            observer.update(event)
        return len(observers)
