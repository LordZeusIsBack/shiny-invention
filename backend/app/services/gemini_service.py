"""Gemini vision extraction. The only module that talks to the LLM; one call per image.

Replaceable: anything with `async extract(image) -> GeminiResult` can stand in (tests use a fake).
"""

import asyncio
import json
import logging
import random
from dataclasses import dataclass
from typing import Protocol

import httpx
from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import AppError
from app.schemas.extraction import GeminiExtraction
from app.services.image_service import ProcessedImage

logger = logging.getLogger(__name__)

EXTRACTION_PROMPT = """\
You are reading a photo of a cosmetic product label. Your only job is transcription.

1. Decide whether the image shows a cosmetic ingredient list. If not, set is_ingredient_label=false and return no ingredients.
2. Find the ingredient list. It may be headed "Ingredients", "Composition", "Contains", "Each ... contains",
   "Active ingredients", "Excipients" or "Inactive ingredients". A label often has more than one of these sections.
   First list every such heading in sections_found. Then return the ingredients of ALL of them, in label order, setting
   section to the heading each one is printed under. "Excipients" is never the complete list when an active section
   (for example "Each 10g contains") is also printed: active plant extracts are ingredients too.
3. Return one entry per ingredient, copied exactly as printed: keep the original spelling, capitalisation, parentheses,
   hyphens, numbers and any amount printed with it (for example "10mg" or "Q.S."). Do not correct, translate,
   expand or standardise names.
4. Number positions 1, 2, 3, ... in the order they appear.
5. If part of a name is illegible, give only what you can read, set is_readable=false and lower confidence.
   Never guess missing letters or add ingredients that are not visible. Describe illegible parts of the ingredient
   list in unreadable_sections. Leave it empty if the ingredient list itself is fully readable, even if other text
   on the label (descriptions, directions, cautions, addresses) is blurry.
6. product_name and brand: only if clearly printed, otherwise null.
7. Do not comment on safety, toxicity, suitability or concentrations. extraction_notes is only for reading problems
   (glare, blur, cut-off text, curved surface).
"""


@dataclass(frozen=True)
class GeminiResult:
    extraction: GeminiExtraction
    raw_text: str
    model: str
    attempts: int


class ExtractionClient(Protocol):
    model: str

    async def extract(self, image: ProcessedImage) -> GeminiResult: ...


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, errors.ServerError):
        return True
    if isinstance(exc, errors.ClientError):
        return exc.code in (408, 429)
    return isinstance(exc, (httpx.TransportError, asyncio.TimeoutError, TimeoutError))


def _to_app_error(exc: BaseException) -> AppError:
    if isinstance(exc, errors.ClientError):
        if exc.code in (401, 403) or "API key" in str(exc):
            return AppError(502, "gemini_auth_failed",
                            "Gemini rejected the API key. Check GEMINI_API_KEY in .env.")
        if exc.code == 404:
            return AppError(502, "gemini_model_not_found",
                            "The configured GEMINI_MODEL was not found. Check the model name in .env.")
        if exc.code == 429:
            return AppError(503, "gemini_rate_limited",
                            "Gemini rate limit or quota reached. Try again later.")
        return AppError(502, "gemini_request_rejected", f"Gemini rejected the request (HTTP {exc.code}).")
    if isinstance(exc, errors.ServerError):
        return AppError(503, "gemini_unavailable", "Gemini is temporarily unavailable. Try again later.")
    if isinstance(exc, (httpx.TimeoutException, asyncio.TimeoutError, TimeoutError)):
        return AppError(504, "gemini_timeout", "Gemini did not respond in time.")
    if isinstance(exc, httpx.TransportError):
        return AppError(503, "gemini_network_error", "Could not reach Gemini (network error).")
    return AppError(502, "gemini_error", "Unexpected error while calling Gemini.")


def parse_extraction(raw_text: str | None) -> GeminiExtraction:
    """Validate model output independently of the SDK's own parsing."""
    if not raw_text or not raw_text.strip():
        raise AppError(502, "gemini_empty_response", "Gemini returned an empty response.")
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise AppError(502, "gemini_invalid_json", "Gemini returned malformed JSON.") from exc
    try:
        return GeminiExtraction.model_validate(data)
    except ValidationError as exc:
        raise AppError(502, "gemini_invalid_schema",
                       "Gemini's response did not match the expected extraction schema.") from exc


class GeminiService:
    def __init__(self, settings: Settings, client: genai.Client | None = None) -> None:
        self.model = settings.gemini_model
        self._max_retries = settings.gemini_max_retries
        self._timeout_s = settings.gemini_timeout_seconds
        self._api_key = settings.gemini_api_key
        self._client = client

    @property
    def configured(self) -> bool:
        return self._client is not None or self._api_key is not None

    def _get_client(self) -> genai.Client:
        if self._client is None:
            if self._api_key is None:
                raise AppError(503, "gemini_not_configured",
                               "GEMINI_API_KEY is not set. Add it to .env and restart the server.")
            self._client = genai.Client(
                api_key=self._api_key.get_secret_value(),
                http_options=types.HttpOptions(timeout=int(self._timeout_s * 1000)),
            )
        return self._client

    async def extract(self, image: ProcessedImage) -> GeminiResult:
        client = self._get_client()
        config = types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_schema=GeminiExtraction,
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH,  # small label text
        )
        contents = [types.Part.from_bytes(data=image.data, mime_type=image.mime_type), EXTRACTION_PROMPT]

        attempt = 0
        while True:
            attempt += 1
            try:
                response = await asyncio.wait_for(
                    client.aio.models.generate_content(model=self.model, contents=contents, config=config),
                    timeout=self._timeout_s + 5,
                )
                break
            except Exception as exc:  # classified below; never swallowed
                if _is_transient(exc) and attempt <= self._max_retries:
                    delay = min(2 ** (attempt - 1), 8) + random.uniform(0, 0.5)
                    logger.warning("gemini transient error attempt=%d type=%s retry_in=%.1fs",
                                   attempt, type(exc).__name__, delay)
                    await asyncio.sleep(delay)
                    continue
                logger.error("gemini call failed attempt=%d type=%s code=%s", attempt,
                             type(exc).__name__, getattr(exc, "code", None))
                raise _to_app_error(exc) from exc

        raw_text = response.text
        if not raw_text:
            feedback = getattr(response, "prompt_feedback", None)
            reason = getattr(feedback, "block_reason", None)
            logger.error("gemini empty response block_reason=%s", reason)
        extraction = parse_extraction(raw_text)
        logger.info("gemini extraction ok model=%s attempts=%d ingredients=%d",
                    self.model, attempt, len(extraction.ingredients))
        return GeminiResult(extraction, raw_text or "", self.model, attempt)
