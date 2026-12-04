import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response
from fastapi.testclient import TestClient

from src.bootstrap.middleware import register_middleware
from src.platform.http.untrusted_media import (
    UNTRUSTED_MEDIA_CSP,
    UntrustedMediaHeadersMiddleware,
    is_active_content_upload,
)

SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(document.domain)</script></svg>'


def _app(wire):
    app = FastAPI()
    wire(app)

    @app.get("/api/media/uploads/evil.svg")
    def svg():
        return Response(SVG, media_type="image/svg+xml", headers={"Content-Disposition": 'inline; filename="evil.svg"'})

    @app.get("/api/media/generations/g1/0.png")
    def png():
        return Response(b"\x89PNG\r\n\x1a\n", media_type="image/png", headers={"Content-Disposition": 'inline; filename="0.png"'})

    @app.get("/api/media/inspirations/i1/page.html")
    def html():
        return Response(b"<script>alert(1)</script>", media_type="text/html")

    @app.get("/api/media/files/f1/blob")
    def unknown():
        return Response(b"<script>alert(1)</script>", media_type="application/octet-stream")

    @app.get("/api/media/uploads")
    def listing():
        return JSONResponse({"items": []})

    @app.get("/api/other/icon.svg")
    def outside():
        return Response(SVG, media_type="image/svg+xml")

    return app


@pytest.fixture(params=["direct", "registered"])
def client(request, monkeypatch):
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    wire = (lambda app: app.add_middleware(UntrustedMediaHeadersMiddleware)) if request.param == "direct" else register_middleware
    return TestClient(_app(wire))


def test_svg_upload_is_served_as_a_sandboxed_attachment(client):
    response = client.get("/api/media/uploads/evil.svg")

    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="evil.svg"'
    assert response.headers["content-security-policy"] == UNTRUSTED_MEDIA_CSP
    assert "sandbox" in response.headers["content-security-policy"]
    assert "script-src" not in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("path", ["/api/media/inspirations/i1/page.html", "/api/media/files/f1/blob"])
def test_document_and_unknown_types_are_forced_to_download(client, path):
    response = client.get(path)

    assert response.headers["content-disposition"] == "attachment"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_raster_image_stays_inline_but_hardened(client):
    response = client.get("/api/media/generations/g1/0.png")

    assert response.headers["content-disposition"] == 'inline; filename="0.png"'
    assert response.headers["content-security-policy"] == UNTRUSTED_MEDIA_CSP
    assert response.headers["x-content-type-options"] == "nosniff"


def test_json_api_answers_under_media_are_not_turned_into_downloads(client):
    response = client.get("/api/media/uploads")

    assert response.json() == {"items": []}
    assert "content-disposition" not in response.headers


def test_routes_outside_media_are_untouched(client):
    response = client.get("/api/other/icon.svg")

    assert "content-security-policy" not in response.headers
    assert "content-disposition" not in response.headers


@pytest.mark.parametrize(
    "filename, content_type",
    [
        ("evil.svg", "image/svg+xml"),
        ("evil.svg", "image/png"),
        ("evil.SVG", None),
        ("evil.svgz", "image/png"),
        ("evil.png", "image/svg+xml; charset=utf-8"),
        ("page.html", "image/png"),
        ("page.png", "text/html"),
        ("feed.xml", "application/xml"),
    ],
)
def test_active_formats_are_detected_by_name_or_type(filename, content_type):
    assert is_active_content_upload(filename, content_type)


@pytest.mark.parametrize(
    "filename, content_type",
    [("a.png", "image/png"), ("a.mp4", "video/mp4"), ("a.wav", "audio/wav"), ("a.glb", "model/gltf-binary"), (None, None)],
)
def test_passive_formats_are_allowed(filename, content_type):
    assert not is_active_content_upload(filename, content_type)
