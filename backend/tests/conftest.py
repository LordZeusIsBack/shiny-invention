import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.api.deps import get_extractor
from app.core.config import Settings, get_settings
from app.core.database import Base, get_db, make_engine
from app.main import app
from app.schemas.extraction import ExtractedIngredient, GeminiExtraction
from app.services import matching_service
from app.services.gemini_service import GeminiResult
from app.services.image_service import ProcessedImage
from app.services.import_service import import_dataset, load_data_dir

ROOT = Path(__file__).resolve().parents[1]


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--run-live", action="store_true", help="run tests that call the real Gemini API")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--run-live"):
        return
    skip = pytest.mark.skip(reason="live Gemini test; run with: pytest -m live --run-live -s")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _fresh_index_cache() -> Iterator[None]:
    matching_service._cache.clear()
    yield
    matching_service._cache.clear()


@pytest.fixture
def test_settings() -> Settings:
    return Settings(_env_file=None, gemini_api_key=None, admin_api_key="test-admin-key", max_image_size_mb=1)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = make_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as s:
        yield s


@pytest.fixture
def seeded_session(session: Session) -> Session:
    report = import_dataset(session, load_data_dir(ROOT / "data"))
    assert not report.errors
    return session


class FakeExtractor:
    """Stands in for Gemini; records calls so tests can assert one call per image."""

    model = "fake-model"
    configured = True

    def __init__(self, extraction: GeminiExtraction | None = None, error: Exception | None = None) -> None:
        self.extraction = extraction
        self.error = error
        self.calls = 0

    async def extract(self, image: ProcessedImage) -> GeminiResult:
        self.calls += 1
        if self.error:
            raise self.error
        assert self.extraction is not None
        return GeminiResult(self.extraction, self.extraction.model_dump_json(), self.model, 1)


def make_extraction(*names: str, readable: bool = True, **kwargs: object) -> GeminiExtraction:
    return GeminiExtraction(
        is_ingredient_label=kwargs.pop("is_ingredient_label", True),  # type: ignore[arg-type]
        sections_found=kwargs.pop("sections_found", ["Ingredients"]),  # type: ignore[arg-type]
        ingredients=[ExtractedIngredient(original_name=n, section="Ingredients", position=i, confidence=0.95, is_readable=readable)
                     for i, n in enumerate(names, start=1)],
        **kwargs,  # type: ignore[arg-type]
    )


def image_bytes(fmt: str = "JPEG", size: tuple[int, int] = (64, 48)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 180, 160)).save(buf, format=fmt)
    return buf.getvalue()


@pytest.fixture
def fake_extractor() -> FakeExtractor:
    return FakeExtractor(make_extraction("Aqua", "Glycerine", "Phenoxyethanol"))


@pytest.fixture
def client(seeded_session: Session, session_factory: sessionmaker[Session], test_settings: Settings,
           fake_extractor: FakeExtractor) -> Iterator[TestClient]:
    def _db() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_extractor] = lambda: fake_extractor
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
