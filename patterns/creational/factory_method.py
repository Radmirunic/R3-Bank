"""FACTORY METHOD — notification channels.

Problem: each client chooses how to be notified (in-app, SMS, e-mail, push).
Code that does ``if channel == "sms": SmsChannel() elif ...`` in every place
that notifies would need editing for every new channel.

Solution: an abstract creator ``ChannelCreator`` with the factory method
``create_channel()`` and a common algorithm ``deliver()`` that uses the
product. Each concrete creator decides which product to instantiate.
Adding Telegram = one product class + one creator class.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from extensions import db
from models import Notification
from patterns.tracer import PatternTrace


@dataclass
class Message:
    title: str
    body: str
    kind: str = "INFO"  # CREDIT | DEBIT | REWARD | SECURITY | INFO


# ----------------------------- Products ----------------------------------- #
class NotificationChannel(ABC):
    code = "?"
    title = "?"

    @abstractmethod
    def send(self, user, message: Message) -> Notification: ...

    def _store(self, user, message: Message) -> Notification:
        # Every channel also keeps a copy in the in-app feed, marked with its channel.
        n = Notification(
            user_id=user.id,
            title=message.title[:120],
            message=message.body[:255],
            kind=message.kind,
            channel=self.code,
        )
        db.session.add(n)
        return n


class InAppChannel(NotificationChannel):
    code, title = "in_app", "В приложении"

    def send(self, user, message):
        return self._store(user, message)


class SmsChannel(NotificationChannel):
    code, title = "sms", "SMS"

    def send(self, user, message):
        print(f"[SMS → {user.phone or 'нет телефона'}] {message.title}: {message.body}", flush=True)
        return self._store(user, message)


class EmailChannel(NotificationChannel):
    code, title = "email", "E-mail"

    def send(self, user, message):
        print(
            f"[EMAIL → {user.email or 'нет e-mail'}] Subject: {message.title} | {message.body}",
            flush=True,
        )
        return self._store(user, message)


class PushChannel(NotificationChannel):
    code, title = "push", "Push"

    def send(self, user, message):
        print(f"[PUSH → device of @{user.username}] {message.title}", flush=True)
        return self._store(user, message)


# ----------------------------- Creators ----------------------------------- #
class ChannelCreator(ABC):
    @abstractmethod
    def create_channel(self) -> NotificationChannel:
        """The factory method."""

    def deliver(self, user, message: Message, wrap=None) -> Notification:
        channel = self.create_channel()
        PatternTrace.record(
            "Factory Method",
            type(self).__name__,
            f"create_channel() → {type(channel).__name__} (выбор клиента: {channel.title})",
        )
        if wrap:
            channel = wrap(channel)  # Decorators are applied here
        return channel.send(user, message)


class InAppCreator(ChannelCreator):
    def create_channel(self):
        return InAppChannel()


class SmsCreator(ChannelCreator):
    def create_channel(self):
        return SmsChannel()


class EmailCreator(ChannelCreator):
    def create_channel(self):
        return EmailChannel()


class PushCreator(ChannelCreator):
    def create_channel(self):
        return PushChannel()


CREATORS: dict[str, type[ChannelCreator]] = {
    "in_app": InAppCreator,
    "sms": SmsCreator,
    "email": EmailCreator,
    "push": PushCreator,
}
CHANNEL_TITLES = {"in_app": "В приложении", "sms": "SMS", "email": "E-mail", "push": "Push"}


def creator_for(code: str | None) -> ChannelCreator:
    return CREATORS.get(code or "in_app", InAppCreator)()
