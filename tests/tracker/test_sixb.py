from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from scanlate.tracker.downloaders.base import DownloadRequest
from scanlate.tracker.downloaders.sixb import SixBDownloader
from scanlate.tracker.errors import LockedContentError
from scanlate.tracker.sources import sixb
from scanlate.tracker.sources.sixb import (
    SixBAdapter,
    build_image_url,
    manifest_page_files,
    pick_edition,
    pick_image_format,
)

pytestmark = pytest.mark.unit


class FakeResponse:
    def __init__(self, status_code: int, payload=None, content: bytes = b""):
        self.status_code = status_code
        self._payload = payload
        self.content = content

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeClient:
    def __init__(self, responses, fetch_responses=None):
        self.responses = responses
        self.fetch_responses = list(fetch_responses or [])
        self.get_calls: list[tuple[str, dict | None]] = []
        self.post_calls: list[tuple[str, dict | None]] = []
        self.fetch_calls: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return None

    def get(self, path, params=None):
        self.get_calls.append((path, params))
        return self.responses[(path, tuple(sorted((params or {}).items())))]

    def post(self, path, body=None, headers=None):
        self.post_calls.append((path, body))
        return self.responses[("POST", path, tuple(sorted((body or {}).items())))]

    def fetch(self, url, headers=None):
        self.fetch_calls.append(url)
        return self.fetch_responses.pop(0)


def test_sixb_source_helpers():
    assert pick_edition({"editions": {"everyday": {"path": "everyday"}}}) == "everyday"
    assert pick_edition({"editions": {"zoom": {"path": "zoom"}, "everyday": {"path": "everyday"}}}) == "zoom"
    assert pick_image_format({"formats": ["avif", "webp"]}) == "webp"
    assert pick_image_format({"formats": ["avif"]}) == "avif"
    assert pick_image_format({}) == "webp"
    images = {
        "base_url": "https://file.6b-manga.com/c/abc/",
        "signature_query": "Policy=x&Signature=y",
        "editions": {"zoom": {"path": "zoom"}},
        "url_template": "{base_url}{edition}/{format}/{file}.{format}?{signature_query}",
    }
    assert (
        build_image_url(images, "zoom", "webp", "002-003")
        == "https://file.6b-manga.com/c/abc/zoom/webp/002-003.webp?Policy=x&Signature=y"
    )
    manifest = {
        "pages": [
            {"kind": "content", "files": {"whole": "001"}},
            {"kind": "ad_slot", "files": {"whole": "ad"}},
            {"kind": "content", "files": {"whole": "002-003"}},
            {"kind": "content", "files": {}},
        ]
    }
    assert manifest_page_files(manifest) == ["001", "002-003"]


def test_sixb_adapter_parses_work_and_chapters(monkeypatch):
    work = {
        "id": "01M8ZW1DMXKEZD3E2EN4G5TX8E",
        "title": "TWIN×GARDEN",
        "synopsis": "Синопсис",
        "serial_status": "ongoing",
        "publish_weekday": "fri",
        "publish_interval": "weekly",
        "next_update_on": "2099-01-01",
        "key_visual": {"urls": {"webp": "https://file.6b-manga.com/cover.webp"}},
    }
    chapters = {
        "data": [
            {
                "id": "01M8ZW1DNRRCMEAVY43NJYX1ZK",
                "number_label": "第1話",
                "subtitle": "Начало",
                "chapter_number": 1,
                "published_at": "2026-12-24T15:00:00.000Z",
                "access": {"state": "always_free"},
            },
            {
                "id": "01M8ZW1DNRRCMEAVY43NJYX1ZJ",
                "number_label": "第2話",
                "subtitle": None,
                "chapter_number": 2,
                "published_at": "2099-01-01T15:00:00.000Z",
                "access": {"state": "rental_required"},
            },
        ],
        "next_cursor": None,
        "total": 2,
    }
    responses = {
        ("/works/01M8ZW1DMXKEZD3E2EN4G5TX8E", ()): FakeResponse(200, work),
        (
            "/works/01M8ZW1DMXKEZD3E2EN4G5TX8E/chapters",
            (("limit", 100), ("order", "asc")),
        ): FakeResponse(200, chapters),
    }
    fake_client = FakeClient(responses)
    monkeypatch.setattr(sixb, "SixBClient", lambda config: fake_client)
    context = SimpleNamespace(config=SimpleNamespace(data_dir=Path(".")))

    result = SixBAdapter().check("https://6b-manga.com/w/01M8ZW1DMXKEZD3E2EN4G5TX8E", context)

    assert fake_client.post_calls == []
    assert len(result.releases) == 1
    release = result.releases[0]
    assert release.external_id == "01M8ZW1DNRRCMEAVY43NJYX1ZK"
    assert release.number == 1.0
    assert release.label == "第1話 Начало"
    assert release.title == "Начало"
    assert release.url == "https://6b-manga.com/read/01M8ZW1DNRRCMEAVY43NJYX1ZK"
    assert release.access_status == "free"
    assert result.metadata.title_original == "TWIN×GARDEN"
    assert result.metadata.cover_url == "https://file.6b-manga.com/cover.webp"
    assert result.metadata.description == "Синопсис"
    assert result.metadata.next_release_date is not None
    assert result.metadata.next_release_date.isoformat() == "2099-01-01"
    assert "2099" not in str(result.metadata.update_schedule)
    assert result.metadata.update_schedule == "毎週金曜更新"


def test_sixb_adapter_resolves_work_from_read_url(monkeypatch):
    work = {
        "id": "01M8ZW1DMXKEZD3E2EN4G5TX8E",
        "title": "Тайтл",
        "synopsis": "",
    }
    chapters = {
        "data": [
            {
                "id": "01M8ZW1DNRRCMEAVY43NJYX1ZK",
                "number_label": "第1話",
                "subtitle": "",
                "chapter_number": 1,
                "published_at": "2026-12-24T15:00:00.000Z",
                "access": {"state": "always_free"},
            }
        ],
        "next_cursor": None,
    }
    responses = {
        (
            "POST",
            "/chapters/01M8ZW1DNRRCMEAVY43NJYX1ZK/reading-sessions",
            (("purpose", "open"),),
        ): FakeResponse(201, {"worker": True, "work": {"id": "01M8ZW1DMXKEZD3E2EN4G5TX8E"}}),
        ("/works/01M8ZW1DMXKEZD3E2EN4G5TX8E", ()): FakeResponse(200, work),
        (
            "/works/01M8ZW1DMXKEZD3E2EN4G5TX8E/chapters",
            (("limit", 100), ("order", "asc")),
        ): FakeResponse(200, chapters),
    }
    fake_client = FakeClient(responses)
    monkeypatch.setattr(sixb, "SixBClient", lambda config: fake_client)
    context = SimpleNamespace(config=SimpleNamespace(data_dir=Path(".")))

    result = SixBAdapter().check("https://6b-manga.com/read/01M8ZW1DNRRCMEAVY43NJYX1ZK", context)

    assert fake_client.post_calls == [
        ("/chapters/01M8ZW1DNRRCMEAVY43NJYX1ZK/reading-sessions", {"purpose": "open"})
    ]
    assert len(result.releases) == 1
    assert result.metadata.title_original == "Тайтл"


def test_sixb_downloader_saves_manifest_pages(monkeypatch, tmp_path):
    session = {
        "id": "SESSION",
        "images": {
            "base_url": "https://file.6b-manga.com/c/abc/",
            "signature_query": "sig=1",
            "formats": ["avif", "webp"],
            "editions": {"everyday": {"path": "everyday"}, "zoom": {"path": "zoom"}},
        },
        "manifest": {
            "pages": [
                {"kind": "content", "files": {"whole": "001"}},
                {"kind": "ad_slot", "files": {"whole": "ad"}},
                {"kind": "content", "files": {"whole": "002-003"}},
            ]
        },
    }
    responses = {
        (
            "POST",
            "/chapters/01M8ZW1DNRRCMEAVY43NJYX1ZK/reading-sessions",
            (("purpose", "open"),),
        ): FakeResponse(201, session),
    }
    webp = b"RIFF\x24\x00\x00\x00WEBPVP8 "
    fake_client = FakeClient(
        responses,
        fetch_responses=[
            FakeResponse(200, content=webp),
            FakeResponse(200, content=webp),
        ],
    )
    monkeypatch.setattr("scanlate.tracker.downloaders.sixb.SixBClient", lambda config: fake_client)
    request = DownloadRequest(
        series_id=1,
        series_title="Тайтл",
        chapter_id=1,
        platform="6b",
        external_id="01M8ZW1DNRRCMEAVY43NJYX1ZK",
        chapter_url="https://6b-manga.com/read/01M8ZW1DNRRCMEAVY43NJYX1ZK",
        series_url="https://6b-manga.com/w/01M8ZW1DMXKEZD3E2EN4G5TX8E",
        number=1,
        label="第1話",
        context=SimpleNamespace(config=SimpleNamespace(data_dir=tmp_path)),
    )
    target = tmp_path / "raw"
    target.mkdir()

    outcome = SixBDownloader().download(request, target, lambda *_args: None)

    assert outcome.pages == 2
    assert outcome.adapter == "6b-http"
    assert (target / "001.webp").read_bytes() == webp
    assert (target / "002.webp").read_bytes() == webp
    assert fake_client.fetch_calls == [
        "https://file.6b-manga.com/c/abc/zoom/webp/001.webp?sig=1",
        "https://file.6b-manga.com/c/abc/zoom/webp/002-003.webp?sig=1",
    ]


def test_sixb_downloader_reports_locked_chapter(monkeypatch, tmp_path):
    responses = {
        (
            "POST",
            "/chapters/01M8ZW1DNRRCMEAVY43NJYX1ZK/reading-sessions",
            (("purpose", "open"),),
        ): FakeResponse(402, {"code": "rental_required"})
    }
    fake_client = FakeClient(responses)
    monkeypatch.setattr("scanlate.tracker.downloaders.sixb.SixBClient", lambda config: fake_client)
    request = DownloadRequest(
        series_id=1,
        series_title="Тайтл",
        chapter_id=1,
        platform="6b",
        external_id="01M8ZW1DNRRCMEAVY43NJYX1ZK",
        chapter_url=None,
        series_url="https://6b-manga.com/w/01M8ZW1DMXKEZD3E2EN4G5TX8E",
        number=1,
        label="第1話",
        context=SimpleNamespace(config=SimpleNamespace(data_dir=tmp_path)),
    )
    with pytest.raises(LockedContentError):
        SixBDownloader().download(request, tmp_path, lambda *_args: None)
