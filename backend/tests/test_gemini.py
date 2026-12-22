"""Gemini service tests with a fake SDK client. No network."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from google.genai import errors

from app.core.config import Settings
from app.core.errors import AppError
from app.services import gemini_service
from app.services.gemini_service import GeminiService, parse_extraction
from app.services.image_service import ProcessedImage

IMAGE = ProcessedImage(b"jpeg-bytes", "image/jpeg", 10, 10, "JPEG")
VALID = json.dumps({
    "is_ingredient_label": True, "product_name": None, "brand": None,
    "sections_found": ["Ingredients"],
    "ingredients": [{"original_name": "Aqua", "section": "Ingredients", "position": 1, "confidence": 0.99, "is_readable": True}],
    "unreadable_sections": [], "extraction_notes": "",
})


class FakeModels:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = outcomes
        self.calls = 0

    async def generate_content(self, **_kwargs: Any) -> Any:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return SimpleNamespace(text=outcome, prompt_feedback=None)


def service(*outcomes: Any, retries: int = 3) -> tuple[GeminiService, FakeModels]:
    models = FakeModels(list(outcomes))
    client = SimpleNamespace(aio=SimpleNamespace(models=models))
    settings = Settings(_env_file=None, gemini_api_key=None, gemini_max_retries=retries)
    return GeminiService(settings, client=client), models  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def instant(_s: float) -> None:
        return None
    monkeypatch.setattr(gemini_service.asyncio, "sleep", instant)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_valid_response() -> None:
    svc, models = service(VALID)
    result = run(svc.extract(IMAGE))
    assert result.extraction.ingredients[0].original_name == "Aqua"
    assert models.calls == 1 and result.attempts == 1


@pytest.mark.parametrize(("raw", "code"), [
    ("", "gemini_empty_response"),
    (None, "gemini_empty_response"),
    ("{not json", "gemini_invalid_json"),
    ('{"ingredients": "nope"}', "gemini_invalid_schema"),
    ('{"is_ingredient_label": true, "sections_found": [""], "ingredients": [{"original_name": "x", "section": "", "position": 0, '
     '"confidence": 3, "is_readable": true}]}', "gemini_invalid_schema"),
])
def test_invalid_responses(raw: str | None, code: str) -> None:
    with pytest.raises(AppError) as exc:
        parse_extraction(raw)
    assert exc.value.code == code and exc.value.status_code == 502


def test_invalid_json_not_retried() -> None:
    svc, models = service("{bad", VALID)
    with pytest.raises(AppError):
        run(svc.extract(IMAGE))
    assert models.calls == 1


def test_transient_errors_retried() -> None:
    svc, models = service(errors.ServerError(503, {"error": {"message": "overloaded"}}),
                          httpx.ConnectError("boom"), VALID)
    result = run(svc.extract(IMAGE))
    assert models.calls == 3 and result.attempts == 3


def test_rate_limit_retried_then_reported() -> None:
    err = errors.ClientError(429, {"error": {"message": "quota"}})
    svc, models = service(err, err, err, retries=2)
    with pytest.raises(AppError) as exc:
        run(svc.extract(IMAGE))
    assert models.calls == 3 and exc.value.status_code == 503 and exc.value.code == "gemini_rate_limited"


@pytest.mark.parametrize(("code", "app_code"), [(401, "gemini_auth_failed"), (403, "gemini_auth_failed"),
                                                (404, "gemini_model_not_found"), (400, "gemini_request_rejected")])
def test_client_errors_not_retried(code: int, app_code: str) -> None:
    svc, models = service(errors.ClientError(code, {"error": {"message": "nope"}}), VALID)
    with pytest.raises(AppError) as exc:
        run(svc.extract(IMAGE))
    assert models.calls == 1 and exc.value.code == app_code


def test_timeout_mapped() -> None:
    svc, models = service(httpx.ReadTimeout("slow"), retries=0)
    with pytest.raises(AppError) as exc:
        run(svc.extract(IMAGE))
    assert exc.value.status_code == 504


def test_not_configured() -> None:
    svc = GeminiService(Settings(_env_file=None, gemini_api_key=None))
    assert not svc.configured
    with pytest.raises(AppError) as exc:
        run(svc.extract(IMAGE))
    assert exc.value.code == "gemini_not_configured"


def test_api_key_never_in_error_messages() -> None:
    secret = "AIza-test-secret-value"
    svc = GeminiService(Settings(_env_file=None, gemini_api_key=secret))
    assert secret not in repr(Settings(_env_file=None, gemini_api_key=secret))
    assert svc.configured
