"""Tests for async retry with exponential backoff and LLM error classification."""

import unittest
from unittest.mock import AsyncMock, patch

import httpx
from google.genai import errors as genai_errors
from notebooklm import exceptions as nlm_exceptions

from app.backend.utils.retry import (
    RetryableEmptyResponseError,
    is_retryable_llm_error,
    retry_async,
)


class TestRetryAsync(unittest.IsolatedAsyncioTestCase):
    """Test suite for retry_async backoff mechanics."""

    async def test_succeeds_on_first_attempt_without_sleeping(self) -> None:
        sleep_mock = AsyncMock()
        fn = AsyncMock(return_value="ok")

        result = await retry_async(
            fn,
            max_attempts=4,
            initial_delay=2.0,
            max_delay=30.0,
            exp_base=2.0,
            jitter=0.0,
            is_retryable=lambda _: True,
            sleep_fn=sleep_mock,
        )

        self.assertEqual(result, "ok")
        fn.assert_awaited_once()
        sleep_mock.assert_not_awaited()

    async def test_retries_with_exponential_backoff_no_jitter(self) -> None:
        sleep_mock = AsyncMock()
        fn = AsyncMock(
            side_effect=[
                TimeoutError("t1"),
                TimeoutError("t2"),
                TimeoutError("t3"),
                "recovered",
            ]
        )

        result = await retry_async(
            fn,
            max_attempts=4,
            initial_delay=1.0,
            max_delay=30.0,
            exp_base=2.0,
            jitter=0.0,
            is_retryable=is_retryable_llm_error,
            sleep_fn=sleep_mock,
            operation_name="test_op",
        )

        self.assertEqual(result, "recovered")
        self.assertEqual(fn.await_count, 4)
        self.assertEqual(
            [call.args[0] for call in sleep_mock.await_args_list],
            [1.0, 2.0, 4.0],
        )

    async def test_caps_delay_at_max_delay(self) -> None:
        sleep_mock = AsyncMock()
        fn = AsyncMock(
            side_effect=[
                ConnectionError("c1"),
                ConnectionError("c2"),
                ConnectionError("c3"),
                "ok",
            ]
        )

        result = await retry_async(
            fn,
            max_attempts=4,
            initial_delay=2.0,
            max_delay=5.0,
            exp_base=3.0,
            jitter=0.0,
            is_retryable=is_retryable_llm_error,
            sleep_fn=sleep_mock,
        )

        self.assertEqual(result, "ok")
        self.assertEqual(
            [call.args[0] for call in sleep_mock.await_args_list],
            [2.0, 5.0, 5.0],
        )

    async def test_applies_jitter_within_bounds(self) -> None:
        sleep_mock = AsyncMock()
        fn = AsyncMock(side_effect=[TimeoutError("t1"), TimeoutError("t2"), "ok"])

        with patch("app.backend.utils.retry.random.uniform", return_value=0.75) as mock_uniform:
            result = await retry_async(
                fn,
                max_attempts=3,
                initial_delay=2.0,
                max_delay=30.0,
                exp_base=2.0,
                jitter=0.5,
                is_retryable=is_retryable_llm_error,
                sleep_fn=sleep_mock,
            )

        self.assertEqual(result, "ok")
        self.assertEqual(mock_uniform.call_count, 2)
        mock_uniform.assert_any_call(0.5, 1.0)
        self.assertEqual(
            [call.args[0] for call in sleep_mock.await_args_list],
            [1.5, 3.0],
        )

    async def test_exhausted_attempts_raises_last_exception(self) -> None:
        sleep_mock = AsyncMock()
        final_err = TimeoutError("final timeout")
        fn = AsyncMock(side_effect=[TimeoutError("t1"), TimeoutError("t2"), final_err])

        with self.assertRaises(TimeoutError) as ctx:
            await retry_async(
                fn,
                max_attempts=3,
                initial_delay=1.0,
                max_delay=10.0,
                exp_base=2.0,
                jitter=0.0,
                is_retryable=is_retryable_llm_error,
                sleep_fn=sleep_mock,
            )

        self.assertIs(ctx.exception, final_err)
        self.assertEqual(fn.await_count, 3)
        self.assertEqual(sleep_mock.await_count, 2)

    async def test_non_retryable_error_fails_immediately(self) -> None:
        sleep_mock = AsyncMock()
        fn = AsyncMock(side_effect=ValueError("bad input"))

        with self.assertRaises(ValueError):
            await retry_async(
                fn,
                max_attempts=4,
                initial_delay=2.0,
                max_delay=30.0,
                exp_base=2.0,
                jitter=0.0,
                is_retryable=is_retryable_llm_error,
                sleep_fn=sleep_mock,
            )

        fn.assert_awaited_once()
        sleep_mock.assert_not_awaited()

    async def test_invalid_max_attempts_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            await retry_async(AsyncMock(), max_attempts=0)


class TestIsRetryableLLMError(unittest.TestCase):
    """Test suite for transient LLM error classification."""

    def test_google_genai_errors(self) -> None:
        self.assertTrue(
            is_retryable_llm_error(
                genai_errors.ServerError(503, {"error": {"message": "high demand"}})
            )
        )
        self.assertTrue(
            is_retryable_llm_error(
                genai_errors.ServerError(500, {"error": {"message": "internal"}})
            )
        )
        self.assertTrue(
            is_retryable_llm_error(
                genai_errors.ClientError(429, {"error": {"message": "rate limit"}})
            )
        )
        self.assertTrue(
            is_retryable_llm_error(
                genai_errors.ClientError(408, {"error": {"message": "timeout"}})
            )
        )
        self.assertFalse(
            is_retryable_llm_error(
                genai_errors.ClientError(400, {"error": {"message": "invalid arg"}})
            )
        )
        self.assertFalse(
            is_retryable_llm_error(
                genai_errors.ClientError(403, {"error": {"message": "forbidden"}})
            )
        )
        self.assertFalse(
            is_retryable_llm_error(
                genai_errors.ClientError(404, {"error": {"message": "not found"}})
            )
        )

    def test_notebooklm_errors(self) -> None:
        self.assertTrue(
            is_retryable_llm_error(nlm_exceptions.RateLimitError("rate limited"))
        )
        self.assertTrue(
            is_retryable_llm_error(nlm_exceptions.ServerError("server busy"))
        )
        self.assertTrue(
            is_retryable_llm_error(nlm_exceptions.NetworkError("connection reset"))
        )
        self.assertTrue(
            is_retryable_llm_error(nlm_exceptions.RPCTimeoutError("rpc timeout"))
        )
        self.assertTrue(
            is_retryable_llm_error(nlm_exceptions.WaitTimeoutError("wait timeout"))
        )
        self.assertFalse(
            is_retryable_llm_error(nlm_exceptions.AuthError("expired cookie"))
        )
        self.assertFalse(
            is_retryable_llm_error(nlm_exceptions.ClientError("bad rpc"))
        )

    def test_transport_and_empty_response_errors(self) -> None:
        self.assertTrue(is_retryable_llm_error(TimeoutError("timeout")))
        self.assertTrue(is_retryable_llm_error(ConnectionError("conn reset")))
        self.assertTrue(is_retryable_llm_error(httpx.ReadTimeout("read timeout")))
        self.assertTrue(is_retryable_llm_error(httpx.ConnectError("connect fail")))
        self.assertTrue(
            is_retryable_llm_error(RetryableEmptyResponseError("empty response"))
        )
        self.assertFalse(is_retryable_llm_error(ValueError("bad value")))
        self.assertFalse(is_retryable_llm_error(RuntimeError("unexpected")))
        self.assertFalse(is_retryable_llm_error(FileNotFoundError("missing")))
