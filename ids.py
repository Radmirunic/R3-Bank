"""Random public identifiers for ledger rows and requests."""

import random
import string


def random_id(prefix: str) -> str:
    return prefix + "".join(
        random.SystemRandom().choices(string.ascii_uppercase + string.digits, k=8)
    )


def generate_txn_id() -> str:
    return random_id("TXN-")
