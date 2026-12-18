"""DECORATOR — extra behaviour for any notification channel.

Problem: messages must hide IBAN/card numbers (personal data law), security
alerts must be marked as urgent, and every delivery must be logged. Making
subclasses for each combination (MaskedSms, UrgentMaskedEmail, ...) would
explode: 4 channels × 2^3 options.

Solution: decorators implement the same NotificationChannel interface, hold
a wrapped channel and add one responsibility each. They are stacked at run
time in any order and work with any product the Factory Method created.
"""

from __future__ import annotations

import re
from collections import deque
from datetime import datetime

from patterns.creational.factory_method import Message, NotificationChannel
from patterns.tracer import PatternTrace

IBAN_IN_TEXT = re.compile(r"\bKZ\d{2}[0-9A-Z]{12}([0-9A-Z]{4})\b")
CARD_IN_TEXT = re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}[ -]?(\d{4})\b")

DELIVERY_LOG: deque[dict] = deque(maxlen=100)


class ChannelDecorator(NotificationChannel):
    def __init__(self, wrapped: NotificationChannel):
        self._wrapped = wrapped
        self.code = wrapped.code
        self.title = wrapped.title

    def send(self, user, message: Message):
        return self._wrapped.send(user, message)


class MaskSensitiveDataDecorator(ChannelDecorator):
    """Masks IBANs and card numbers: KZ12…3456 → KZ••••3456."""

    def send(self, user, message):
        body = IBAN_IN_TEXT.sub(lambda m: "KZ••••" + m.group(1), message.body)
        body = CARD_IN_TEXT.sub(lambda m: "•••• " + m.group(1), body)
        PatternTrace.record(
            "Decorator",
            "MaskSensitiveDataDecorator",
            "реквизиты замаскированы" if body != message.body else "нечего маскировать",
        )
        return super().send(user, Message(message.title, body, message.kind))


class SecurityAlertDecorator(ChannelDecorator):
    """Marks the message as a security alert."""

    def send(self, user, message):
        PatternTrace.record("Decorator", "SecurityAlertDecorator", "добавлена метка «Безопасность»")
        return super().send(user, Message("🔒 " + message.title, message.body, "SECURITY"))


class DeliveryLogDecorator(ChannelDecorator):
    """Writes every delivery to the delivery log (shown on the Security page)."""

    def send(self, user, message):
        result = super().send(user, message)
        DELIVERY_LOG.appendleft(
            {
                "user": user.username,
                "channel": self.code,
                "title": message.title,
                "at": datetime.now().strftime("%H:%M:%S"),
            }
        )
        PatternTrace.record(
            "Decorator", "DeliveryLogDecorator", f"доставка через «{self.title}» записана в журнал"
        )
        return result


def decorate(channel: NotificationChannel, *, security: bool = False) -> NotificationChannel:
    """Stacks decorators: Log( Security?( Mask( channel ) ) )."""
    channel = MaskSensitiveDataDecorator(channel)
    if security:
        channel = SecurityAlertDecorator(channel)
    return DeliveryLogDecorator(channel)
