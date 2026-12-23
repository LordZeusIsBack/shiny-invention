from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.errors import AppError
from tests.conftest import FakeExtractor, image_bytes


def screen(client: TestClient, data: bytes | None = None, **form: str):  # type: ignore[no-untyped-def]
    return client.post("/api/v1/screen", files={"file": ("label.jpg", data or image_bytes(), "image/jpeg")},
                       data=form)


def test_root(client: TestClient) -> None:
    body = client.get("/").json()
    assert body["status"] == "ok" and body["version"]


def test_health(client: TestClient) -> None:
    body = client.get("/health").json()
    assert body["database_connected"] and body["database_initialised"]
    assert body["ingredient_count"] >= 100 and body["gemini_configured"] is True
    assert "key" not in str(body).lower()


def test_screen_and_history(client: TestClient, fake_extractor: FakeExtractor) -> None:
    r = screen(client, product_name="My Cream", brand="Acme")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["product"] == {"name": "My Cream", "brand": "Acme"}
    assert body["matching_summary"]["exact_matches"] == 2 and body["matching_summary"]["alias_matches"] == 1
    assert body["overall_status"] == "completed" and "not a medical diagnosis" in body["disclaimer"]
    assert fake_extractor.calls == 1

    listing = client.get("/api/v1/screenings").json()
    assert listing["total"] == 1 and listing["items"][0]["product_name"] == "My Cream"
    stored = client.get(f"/api/v1/screenings/{body['screening_id']}").json()
    assert stored["ingredients"] == body["ingredients"]
    assert client.get("/api/v1/screenings/9999").status_code == 404


def test_screen_rejects_bad_uploads(client: TestClient) -> None:
    assert screen(client, b"definitely not an image").status_code == 422
    big = screen(client, b"\xff" * (1024 * 1024 + 10))  # test limit is 1 MB
    assert big.status_code == 413 and big.json()["error"]["code"] == "invalid_image"
    assert client.post("/api/v1/screen").status_code == 422  # missing file


def test_screen_gemini_error_is_safe(client: TestClient, fake_extractor: FakeExtractor) -> None:
    fake_extractor.error = AppError(503, "gemini_not_configured", "GEMINI_API_KEY is not set.")
    r = screen(client)
    assert r.status_code == 503 and r.json()["error"]["code"] == "gemini_not_configured"
    assert client.get("/api/v1/screenings").json()["total"] == 0


def test_search(client: TestClient) -> None:
    by_name = client.get("/api/v1/ingredients/search", params={"name": "glycer"}).json()
    assert "Glycerin" in [i["inci_name"] for i in by_name["items"]]
    by_alias = client.get("/api/v1/ingredients/search", params={"name": "vitamin e"}).json()
    assert "Tocopherol" in [i["inci_name"] for i in by_alias["items"]]
    by_cat = client.get("/api/v1/ingredients/search", params={"category": "uv_filter", "limit": 2}).json()
    assert by_cat["total"] >= 5 and len(by_cat["items"]) == 2
    assert client.get("/api/v1/ingredients/search", params={"category": "nope"}).status_code == 422
    injection = client.get("/api/v1/ingredients/search", params={"name": "' OR 1=1 --"}).json()
    assert injection["total"] == 0


def test_ingredient_detail(client: TestClient) -> None:
    item = client.get("/api/v1/ingredients/search", params={"name": "phenoxyethanol"}).json()["items"][0]
    detail = client.get(f"/api/v1/ingredients/{item['id']}").json()
    assert detail["assessments"][0]["jurisdiction"] == "EU"
    assert client.get("/api/v1/ingredients/999999").status_code == 404


def test_import_requires_admin_key(client: TestClient) -> None:
    payload = {"ingredients": [{"inci_name": "Demo Ingredient X", "category": "other",
                                "verification_status": "demo"}]}
    assert client.post("/api/v1/ingredients/import", json=payload).status_code == 403
    assert client.post("/api/v1/ingredients/import", json=payload,
                       headers={"X-Admin-Key": "wrong"}).status_code == 403
    ok = client.post("/api/v1/ingredients/import", json=payload, headers={"X-Admin-Key": "test-admin-key"})
    assert ok.status_code == 200 and ok.json()["ingredients"]["inserted"] == 1


@pytest.mark.parametrize(("method", "path", "status", "code", "text"), [
    ("POST", "/api/v1/screen", 422, "validation_error", "file"),
    ("GET", "/api/v1/screenings?limit=0", 422, "validation_error", "limit"),
    ("GET", "/api/v1/screenings/abc", 422, "validation_error", "screening_id"),
    ("GET", "/api/v1/screenings/9999", 404, "not_found", "9999"),
    ("GET", "/no/such/path", 404, "not_found", "Not Found"),
    ("DELETE", "/api/v1/screenings", 405, "method_not_allowed", "Method"),
])
def test_all_errors_share_one_shape(client: TestClient, method: str, path: str, status: int, code: str,
                                    text: str) -> None:
    r = client.request(method, path)
    assert r.status_code == status
    assert set(r.json()) == {"error"} and set(r.json()["error"]) == {"code", "message"}
    assert r.json()["error"]["code"] == code and text in r.json()["error"]["message"]


def test_validation_error_does_not_echo_input(client: TestClient) -> None:
    r = client.get("/api/v1/screenings", params={"limit": "private-value"})
    assert r.status_code == 422 and "private-value" not in r.text


def test_openapi_documents_the_real_error_shape(client: TestClient) -> None:
    assert "HTTPValidationError" not in client.get("/openapi.json").text


def test_timestamps_carry_utc_offset(client: TestClient) -> None:
    body = screen(client).json()
    urls = f"/api/v1/screenings/{body['screening_id']}", "/api/v1/screenings"
    detail, listing = (client.get(u).json() for u in urls)
    for value in (body["created_at"], detail["created_at"], listing["items"][0]["created_at"]):
        assert datetime.fromisoformat(value).utcoffset() == timedelta(0)
