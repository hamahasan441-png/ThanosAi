"""Errors for web intelligence. They never include a fetched page or a secret."""

from __future__ import annotations


class WebError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
