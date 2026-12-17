"""LLM provider interface."""

from __future__ import annotations

from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Provider could not produce a result (unreachable, auth, rate limit, refusal...)."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class LLMOutputError(LLMError):
    """Provider answered but the output did not match the schema."""


class LLMProvider(Protocol):
    name: str
    model: str

    async def generate(self, *, system: str, user: str, schema: type[T]) -> T:
        """Return an instance of ``schema`` (validated)."""
        ...
