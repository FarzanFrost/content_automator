"""Async retry with exponential backoff and transient LLM error classification."""

import asyncio
import logging
import random
from typing import Any, Awaitable, Callable, Optional, TypeVar

import httpx

try:
    from google.genai import errors as genai_errors
except ImportError:  # pragma: no cover
    genai_errors = None  # type: ignore[assignment]

try:
    from notebooklm import exceptions as nlm_exceptions
except ImportError:  # pragma: no cover
    nlm_exceptions = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

T = TypeVar("T")

RETRYABLE_HTTP_CODES = frozenset({408, 429, 500, 502, 503, 504})
RETRYABLE_API_STATUSES = frozenset(
    {"RESOURCE_EXHAUSTED", "UNAVAILABLE", "DEADLINE_EXCEEDED", "INTERNAL"}
)


class RetryableEmptyResponseError(ValueError):
    """Raised when an LLM returns an empty response that may recover on retry."""


def is_retryable_llm_error(exc: BaseException) -> bool:
    """Return True if exc represents a transient rate-limit, demand, or network failure."""
    if isinstance(exc, RetryableEmptyResponseError):
        return True

    if isinstance(
        exc,
        (TimeoutError, ConnectionError, httpx.TimeoutException, httpx.TransportError),
    ):
        return True

    if genai_errors is not None and isinstance(exc, genai_errors.APIError):
        if isinstance(exc, genai_errors.ServerError):
            return True
        if getattr(exc, "code", None) in RETRYABLE_HTTP_CODES:
            return True
        status = getattr(exc, "status", None)
        if isinstance(status, str) and status.upper() in RETRYABLE_API_STATUSES:
            return True
        return False

    if nlm_exceptions is not None:
        if isinstance(
            exc,
            (
                nlm_exceptions.RateLimitError,
                nlm_exceptions.ServerError,
                nlm_exceptions.NetworkError,
                nlm_exceptions.WaitTimeoutError,
            ),
        ):
            return True
        if isinstance(exc, nlm_exceptions.NotebookLMError):
            return False

    return False


def _compute_backoff_delay(
    attempt: int,
    initial_delay: float,
    max_delay: float,
    exp_base: float,
    jitter: float,
) -> float:
    """Calculate capped exponential backoff delay with optional downward jitter."""
    delay = min(max_delay, initial_delay * (exp_base**attempt))
    if jitter > 0:
        low = max(0.0, 1.0 - jitter)
        delay *= random.uniform(low, 1.0)
    return max(0.0, delay)


async def retry_async(
    fn: Callable[[], Awaitable[T]],
    *,
    max_attempts: int = 4,
    initial_delay: float = 2.0,
    max_delay: float = 30.0,
    exp_base: float = 2.0,
    jitter: float = 0.25,
    is_retryable: Callable[[BaseException], bool] = is_retryable_llm_error,
    sleep_fn: Optional[Callable[[float], Awaitable[Any]]] = None,
    operation_name: str = "llm_call",
) -> T:
    """Execute an async callable with exponential backoff on retryable errors."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1.")

    sleep = sleep_fn or asyncio.sleep

    for attempt in range(max_attempts):
        try:
            return await fn()
        except Exception as exc:
            if attempt >= max_attempts - 1 or not is_retryable(exc):
                raise
            delay = _compute_backoff_delay(
                attempt, initial_delay, max_delay, exp_base, jitter
            )
            logger.warning(
                "%s failed on attempt %d/%d (%s); retrying in %.2fs",
                operation_name,
                attempt + 1,
                max_attempts,
                exc,
                delay,
            )
            await sleep(delay)

    raise RuntimeError("Unreachable retry loop termination.")  # pragma: no cover
