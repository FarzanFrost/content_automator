"""NotebookLM repository wrapping notebooklm-py for content intelligence."""

import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, List, Optional, TypeVar

try:
    from notebooklm import NotebookLMClient
except ImportError:
    NotebookLMClient = Any  # type: ignore[assignment, misc]

from app.backend.config.settings import AppSettings
from app.backend.utils.prompt_manager import PromptManager
from app.backend.utils.retry import RetryableEmptyResponseError, retry_async

T = TypeVar("T")


class NotebookLMRepo:
    """Repository wrapping NotebookLM API to extract audio summaries and hashtags."""

    def __init__(
        self,
        client: Optional[Any] = None,
        auth: Optional[Any] = None,
        prompt_manager: Optional[PromptManager] = None,
    ) -> None:
        """Initialize NotebookLM repository with optional client, auth tokens, or prompt manager."""
        settings = AppSettings.load()
        self._client = client
        self._auth = auth
        self._prompt_manager = prompt_manager or PromptManager()
        self._retry_max_attempts = settings.LLM_RETRY_MAX_ATTEMPTS
        self._retry_initial_delay = settings.LLM_RETRY_INITIAL_DELAY
        self._retry_max_delay = settings.LLM_RETRY_MAX_DELAY
        self._retry_exp_base = settings.LLM_RETRY_EXP_BASE

    async def _retry(self, fn: Callable[[], Awaitable[T]], operation_name: str) -> T:
        """Execute a NotebookLM RPC call with configured exponential backoff retries."""
        return await retry_async(
            fn,
            max_attempts=self._retry_max_attempts,
            initial_delay=self._retry_initial_delay,
            max_delay=self._retry_max_delay,
            exp_base=self._retry_exp_base,
            operation_name=operation_name,
        )

    @asynccontextmanager
    async def _get_client(self) -> AsyncIterator[Any]:
        """Provide NotebookLM client context from injected client, auth, or storage."""
        if self._client is not None:
            yield self._client
            return

        os.environ.setdefault("NOTEBOOKLM_HEADLESS_REAUTH", "1")

        if self._auth is not None:
            async with NotebookLMClient(auth=self._auth, keepalive=600) as client:
                yield client
        else:
            async with NotebookLMClient.from_storage(
                keepalive=600,
                allow_headless=True,
            ) as client:
                yield client

    async def _ingest_and_ask(
        self, audio_path: str, title_prefix: str, question: str, operation_name: str
    ) -> str:
        """Create notebook, upload audio source, and ask a question with per-step retries."""
        async with self._get_client() as client:
            title = f"{title_prefix}_{Path(audio_path).stem}"
            notebook = await self._retry(
                lambda: client.notebooks.create(title=title),
                f"notebooklm.notebooks.create({title_prefix})",
            )

            await self._retry(
                lambda: client.sources.add_file(
                    notebook_id=notebook.id,
                    file_path=audio_path,
                    wait=True,
                ),
                f"notebooklm.sources.add_file({title_prefix})",
            )

            async def _ask_attempt() -> str:
                response = await client.chat.ask(
                    notebook_id=notebook.id,
                    question=question,
                )
                answer = getattr(response, "answer", "")
                if not isinstance(answer, str) or not answer.strip():
                    raise RetryableEmptyResponseError(
                        f"Empty answer from NotebookLM for {operation_name}."
                    )
                return answer

            return await self._retry(_ask_attempt, operation_name)

    async def generate_summary(self, audio_path: str) -> str:
        """Generate comprehensive summary from uploaded audio resource."""
        return await self._ingest_and_ask(
            audio_path=audio_path,
            title_prefix="summary",
            question=self._prompt_manager.get_summary_prompt(),
            operation_name="notebooklm.generate_summary",
        )

    async def generate_hashtags(self, audio_path: str) -> List[str]:
        """Extract relevant YouTube hashtags from uploaded audio resource."""
        raw_text = await self._ingest_and_ask(
            audio_path=audio_path,
            title_prefix="hashtags",
            question=self._prompt_manager.get_hashtags_prompt(),
            operation_name="notebooklm.generate_hashtags",
        )

        found_tags = re.findall(r"#\w+", raw_text)
        if found_tags:
            return found_tags

        # Fallback to comma/whitespace separated words
        tokens = [t.strip().strip(",") for t in raw_text.split()]
        return [f"#{t.lstrip('#')}" for t in tokens if t]
