import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from google.genai import errors as genai_errors

from app.backend.entities.ai_models import ConceptList, ThumbnailConcept
from app.backend.repositories.gemini_repo import GeminiRepo


class TestGeminiRepo(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    async def test_generate_image_saves_bytes(self) -> None:
        mock_inline_data = MagicMock()
        mock_inline_data.data = b"fake-gemini-image-bytes"

        mock_part = MagicMock()
        mock_part.inline_data = mock_inline_data

        mock_content = MagicMock()
        mock_content.parts = [mock_part]

        mock_candidate = MagicMock()
        mock_candidate.content = mock_content

        mock_response = MagicMock()
        mock_response.candidates = [mock_candidate]

        mock_client = MagicMock()
        mock_client.aio.models.generate_content = AsyncMock(return_value=mock_response)

        repo = GeminiRepo(image_client=mock_client)
        output_file = self.tmp_path / "thumbnails" / "thumb_1.png"

        result_path = await repo.generate_image(
            prompt="High quality YouTube thumbnail with glowing neon text",
            output_path=str(output_file),
        )

        self.assertEqual(result_path, str(output_file.resolve()))
        self.assertTrue(output_file.exists())
        self.assertEqual(output_file.read_bytes(), b"fake-gemini-image-bytes")

        mock_client.aio.models.generate_content.assert_awaited_once()
        call_kwargs = mock_client.aio.models.generate_content.call_args.kwargs
        self.assertIsInstance(call_kwargs["model"], str)
        self.assertEqual(
            call_kwargs["contents"],
            "High quality YouTube thumbnail with glowing neon text",
        )

    async def test_generate_image_empty_raises_value_error(self) -> None:
        mock_response = MagicMock()
        mock_response.candidates = []

        mock_client = MagicMock()
        mock_client.aio.models.generate_content = AsyncMock(return_value=mock_response)

        repo = GeminiRepo(image_client=mock_client)
        output_file = self.tmp_path / "thumbnails" / "thumb_empty.png"

        with patch("app.backend.utils.retry.asyncio.sleep", new_callable=AsyncMock):
            with self.assertRaises(ValueError):
                await repo.generate_image(
                    prompt="Prompt",
                    output_path=str(output_file),
                )

        self.assertEqual(mock_client.aio.models.generate_content.await_count, 4)

    async def test_generate_image_retries_on_transient_errors_then_succeeds(self) -> None:
        mock_inline_data = MagicMock()
        mock_inline_data.data = b"recovered-image-bytes"
        mock_part = MagicMock()
        mock_part.inline_data = mock_inline_data
        mock_content = MagicMock()
        mock_content.parts = [mock_part]
        mock_candidate = MagicMock()
        mock_candidate.content = mock_content
        ok_response = MagicMock()
        ok_response.candidates = [mock_candidate]

        mock_client = MagicMock()
        mock_client.aio.models.generate_content = AsyncMock(
            side_effect=[
                genai_errors.ServerError(503, {"error": {"message": "overloaded"}}),
                genai_errors.ClientError(429, {"error": {"message": "quota"}}),
                ok_response,
            ]
        )

        repo = GeminiRepo(image_client=mock_client)
        output_file = self.tmp_path / "thumbnails" / "thumb_retry.png"

        with patch(
            "app.backend.utils.retry.asyncio.sleep", new_callable=AsyncMock
        ) as mock_sleep:
            result_path = await repo.generate_image(
                prompt="Prompt",
                output_path=str(output_file),
            )

        self.assertEqual(result_path, str(output_file.resolve()))
        self.assertEqual(output_file.read_bytes(), b"recovered-image-bytes")
        self.assertEqual(mock_client.aio.models.generate_content.await_count, 3)
        self.assertEqual(mock_sleep.await_count, 2)

    async def test_generate_image_retries_on_empty_response_then_succeeds(self) -> None:
        empty_response = MagicMock()
        empty_response.candidates = []

        mock_inline_data = MagicMock()
        mock_inline_data.data = b"eventual-image-bytes"
        mock_part = MagicMock()
        mock_part.inline_data = mock_inline_data
        mock_content = MagicMock()
        mock_content.parts = [mock_part]
        mock_candidate = MagicMock()
        mock_candidate.content = mock_content
        ok_response = MagicMock()
        ok_response.candidates = [mock_candidate]

        mock_client = MagicMock()
        mock_client.aio.models.generate_content = AsyncMock(
            side_effect=[empty_response, ok_response]
        )

        repo = GeminiRepo(image_client=mock_client)
        output_file = self.tmp_path / "thumbnails" / "thumb_empty_retry.png"

        with patch(
            "app.backend.utils.retry.asyncio.sleep", new_callable=AsyncMock
        ) as mock_sleep:
            result_path = await repo.generate_image(
                prompt="Prompt",
                output_path=str(output_file),
            )

        self.assertEqual(result_path, str(output_file.resolve()))
        self.assertEqual(output_file.read_bytes(), b"eventual-image-bytes")
        self.assertEqual(mock_client.aio.models.generate_content.await_count, 2)
        mock_sleep.assert_awaited_once()

    async def test_generate_image_fails_immediately_on_non_retryable_client_error(self) -> None:
        mock_client = MagicMock()
        mock_client.aio.models.generate_content = AsyncMock(
            side_effect=genai_errors.ClientError(400, {"error": {"message": "bad request"}})
        )

        repo = GeminiRepo(image_client=mock_client)
        output_file = self.tmp_path / "thumbnails" / "thumb_bad.png"

        with patch(
            "app.backend.utils.retry.asyncio.sleep", new_callable=AsyncMock
        ) as mock_sleep:
            with self.assertRaises(genai_errors.ClientError):
                await repo.generate_image(
                    prompt="Prompt",
                    output_path=str(output_file),
                )

        mock_client.aio.models.generate_content.assert_awaited_once()
        mock_sleep.assert_not_awaited()

    async def test_generate_structured_concepts_returns_concept_list(self) -> None:
        # Create a mock image file
        mock_img_path = self.tmp_path / "source.png"
        mock_img_path.write_bytes(b"image-binary-data")

        expected_concept = ThumbnailConcept(
            category="educational",
            visual_hook="Brain exploding with light",
            design_directive="Split screen layout",
            text_hook="Stop Doing This!",
            color_theory="High contrast yellow and black",
        )
        expected_list = ConceptList(concepts=[expected_concept])

        mock_response = MagicMock()
        mock_response.text = expected_list.model_dump_json()

        mock_client = MagicMock()
        mock_client.aio.models.generate_content = AsyncMock(return_value=mock_response)

        repo = GeminiRepo(concepts_client=mock_client)

        result = await repo.generate_structured_concepts(
            prompt="Analyze this visual and generate thumbnail concepts",
            image_path=str(mock_img_path),
        )

        self.assertIsInstance(result, ConceptList)
        self.assertEqual(len(result.concepts), 1)
        self.assertEqual(result.concepts[0].text_hook, "Stop Doing This!")
        self.assertEqual(result.concepts[0].category, "educational")
        mock_client.aio.models.generate_content.assert_awaited_once()

    async def test_generate_structured_concepts_retries_on_rate_limit_and_empty_text(
        self,
    ) -> None:
        mock_img_path = self.tmp_path / "source_retry.png"
        mock_img_path.write_bytes(b"image-binary-data")

        expected_concept = ThumbnailConcept(
            category="educational",
            visual_hook="Brain exploding with light",
            design_directive="Split screen layout",
            text_hook="Stop Doing This!",
            color_theory="High contrast yellow and black",
        )
        expected_list = ConceptList(concepts=[expected_concept])

        empty_response = MagicMock()
        empty_response.text = ""

        ok_response = MagicMock()
        ok_response.text = expected_list.model_dump_json()

        mock_client = MagicMock()
        mock_client.aio.models.generate_content = AsyncMock(
            side_effect=[
                genai_errors.ClientError(429, {"error": {"message": "rate limit"}}),
                empty_response,
                ok_response,
            ]
        )

        repo = GeminiRepo(concepts_client=mock_client)

        with patch(
            "app.backend.utils.retry.asyncio.sleep", new_callable=AsyncMock
        ) as mock_sleep:
            result = await repo.generate_structured_concepts(
                prompt="Analyze",
                image_path=str(mock_img_path),
            )

        self.assertEqual(len(result.concepts), 1)
        self.assertEqual(mock_client.aio.models.generate_content.await_count, 3)
        self.assertEqual(mock_sleep.await_count, 2)
