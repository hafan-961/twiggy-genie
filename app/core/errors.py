"""Errors a user or client can act on."""


class AppError(Exception):
    """A rule said no. `code` is stable; `message` says what to do next."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
