"""ADAPTER — external bank gateways.

Problem: R3 must send money to other banks, and every bank exposes a
different, incompatible API. "Steppe Bank" speaks legacy XML (SWIFT-like
message, amount as a decimal string); "Alatau Bank" has a JSON Open API with
the amount as a float in tenge and its own status codes. The Command must not
know any of that.

Solution: one target interface ``PaymentGateway.send(iban, holder,
amount_tiyn, reference)``. An adapter per bank wraps the foreign client
(adaptee) and converts units, formats and responses both ways.
The external APIs are simulated: an IBAN ending in 0000 is rejected, so the
failure path (rollback) can be demonstrated.
"""

from __future__ import annotations

import re
import secrets
from abc import ABC, abstractmethod
from dataclasses import dataclass

from money import fmt_kzt
from patterns.tracer import PatternTrace

IBAN_RE = re.compile(r"^KZ\d{2}[0-9A-Z]{16}$")


@dataclass
class GatewayReceipt:
    ok: bool
    external_ref: str | None
    message: str


class PaymentGateway(ABC):
    """Target interface the rest of R3 depends on."""

    code = "?"
    title = "?"

    @abstractmethod
    def send(self, iban: str, holder: str, amount_tiyn: int, reference: str) -> GatewayReceipt: ...

    @abstractmethod
    def recall(self, external_ref: str | None) -> bool: ...


# --------------------------------------------------------------------------- #
# Adaptees: foreign APIs with incompatible interfaces (simulated)
# --------------------------------------------------------------------------- #
class LegacySwiftClient:
    """Steppe Bank: XML in, XML out; amount as a string with 2 decimals."""

    def transmit(self, xml_message: str) -> str:
        account = re.search(r"<Account>(.*?)</Account>", xml_message).group(1)
        if account.endswith("0000"):
            return '<Ack status="RJCT" reason="AC01 account closed"/>'
        return f'<Ack status="ACSC" uetr="STP{secrets.token_hex(5).upper()}"/>'

    def cancel(self, uetr: str) -> str:
        return '<Ack status="CNCL"/>'


class AlatauOpenApi:
    """Alatau Bank: JSON-like dicts, amount as float tenge, numeric result codes."""

    def create_payment(self, payload: dict) -> dict:
        if payload["beneficiary_account"].endswith("0000"):
            return {"result_code": 404, "error": "beneficiary not found"}
        return {
            "result_code": 0,
            "payment": {"id": f"ALT-{secrets.token_hex(4).upper()}", "state": "ACCEPTED"},
        }

    def revoke_payment(self, payment_id: str) -> dict:
        return {"result_code": 0}


# --------------------------------------------------------------------------- #
# Adapters
# --------------------------------------------------------------------------- #
class SteppeSwiftAdapter(PaymentGateway):
    code = "STEPPE"
    title = "Steppe Bank (XML/SWIFT)"

    def __init__(self, client: LegacySwiftClient | None = None):
        self._client = client or LegacySwiftClient()

    def send(self, iban, holder, amount_tiyn, reference) -> GatewayReceipt:
        xml = (
            f"<Pmt><Account>{iban}</Account><Name>{holder}</Name>"
            f'<Amt Ccy="KZT">{amount_tiyn / 100:.2f}</Amt><Ref>{reference[:35]}</Ref></Pmt>'
        )
        PatternTrace.record(
            "Adapter",
            "SteppeSwiftAdapter",
            f'тиыны → XML: <Amt Ccy="KZT">{amount_tiyn / 100:.2f}</Amt>',
        )
        answer = self._client.transmit(xml)
        ok = 'status="ACSC"' in answer
        ref = re.search(r'uetr="(.*?)"', answer)
        PatternTrace.record("Adapter", "SteppeSwiftAdapter", f"XML-ответ → GatewayReceipt(ok={ok})")
        return GatewayReceipt(
            ok,
            ref.group(1) if ref else None,
            "принято" if ok else re.search(r'reason="(.*?)"', answer).group(1),
        )

    def recall(self, external_ref) -> bool:
        return "CNCL" in self._client.cancel(external_ref or "")


class AlatauApiAdapter(PaymentGateway):
    code = "ALATAU"
    title = "Alatau Bank (Open API)"

    def __init__(self, api: AlatauOpenApi | None = None):
        self._api = api or AlatauOpenApi()

    def send(self, iban, holder, amount_tiyn, reference) -> GatewayReceipt:
        payload = {
            "beneficiary_account": iban,
            "beneficiary_name": holder,
            "sum": round(amount_tiyn / 100, 2),
            "currency": "KZT",
            "purpose": reference,
        }
        PatternTrace.record(
            "Adapter",
            "AlatauApiAdapter",
            f"тиыны → JSON: sum={payload['sum']} ({fmt_kzt(amount_tiyn)})",
        )
        answer = self._api.create_payment(payload)
        ok = answer.get("result_code") == 0
        PatternTrace.record(
            "Adapter",
            "AlatauApiAdapter",
            f"result_code={answer.get('result_code')} → GatewayReceipt(ok={ok})",
        )
        return GatewayReceipt(
            ok,
            answer.get("payment", {}).get("id"),
            "принято" if ok else answer.get("error", "ошибка"),
        )

    def recall(self, external_ref) -> bool:
        return self._api.revoke_payment(external_ref or "").get("result_code") == 0


def default_gateways() -> dict[str, PaymentGateway]:
    return {g.code: g for g in (SteppeSwiftAdapter(), AlatauApiAdapter())}
