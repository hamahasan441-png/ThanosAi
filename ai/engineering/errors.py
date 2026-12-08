"""Errors for the engineering engine. Messages never carry file contents or secrets."""

from __future__ import annotations


class EngineeringError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
