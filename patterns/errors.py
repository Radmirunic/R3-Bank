"""Domain errors shared by all patterns."""


class BankError(Exception):
    """Business-rule violation. ``code`` is the HTTP status the API returns."""

    def __init__(self, msg: str, code: int = 400, **extra):
        super().__init__(msg)
        self.msg = msg
        self.code = code
        self.extra = extra


class InvalidTransition(BankError):
    """Raised by the State pattern when an action is not allowed in the current state."""

    def __init__(self, msg: str):
        super().__init__(msg, 409)
