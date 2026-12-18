"""SINGLETON — BankCore.

Problem: limits, fraud thresholds, the event bus, the command history and the
registry of external gateways must be the same object for every request.
Two copies would mean two different fraud thresholds or observers that never
receive events.

Solution: BankCore controls its own instantiation in ``__new__`` (double-checked
locking, thread safe). Every ``BankCore()`` call returns the same instance.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime

from money import TIYN
from patterns.behavioral.command import CommandInvoker
from patterns.behavioral.observer import EventBus
from patterns.tracer import PatternTrace


@dataclass
class BankConfig:
    """Business rules in one place (all money in tiyn)."""

    # Anti-fraud (Chain of Responsibility)
    block_score: int = 80  # score >= block_score  -> BLOCKED
    review_score: int = 30  # score >= review_score -> allowed + security alert
    large_amount_tiyn: int = 30_000 * TIYN
    drain_ratio: float = 0.9  # sending >= 90 % of the wallet balance
    velocity_window_min: int = 10
    velocity_max_count: int = 3  # >= 3 outgoing transfers in the window
    night_start_hour: int = 0  # Asia/Almaty local time
    night_end_hour: int = 6
    utc_offset_hours: int = 5
    # Fees (Strategy)
    interbank_standard_rate: float = 0.003
    interbank_standard_min_tiyn: int = 50 * TIYN
    interbank_instant_rate: float = 0.01
    interbank_instant_min_tiyn: int = 150 * TIYN
    # Command undo window
    reversal_window_min: int = 10
    # Proxy
    max_pin_attempts: int = 3


class BankCore:
    _instance: "BankCore | None" = None
    _lock = threading.Lock()

    def __new__(cls) -> "BankCore":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:  # double-checked locking
                    instance = super().__new__(cls)
                    instance._bootstrap()
                    cls._instance = instance
        PatternTrace.record(
            "Singleton",
            "BankCore",
            f"BankCore() → тот же экземпляр #{id(cls._instance) % 10000} (конфиг, EventBus, журнал команд)",
            once=True,
        )
        return cls._instance

    def _bootstrap(self) -> None:
        self.config = BankConfig()
        self.event_bus = EventBus()
        self.invoker = CommandInvoker()
        self.gateways: dict = {}
        self.stats: dict[str, int] = {"blocked": 0, "flagged": 0, "completed": 0, "reversed": 0}
        self.started_at = datetime.now()
        self.wired = False

    @classmethod
    def reset_for_tests(cls) -> None:
        with cls._lock:
            cls._instance = None
