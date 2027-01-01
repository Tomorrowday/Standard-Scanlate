from __future__ import annotations

import json
from typing import Any

import pytest

from scanlate.discovery import (
    comicdays,
    comicwalker,
    common,
    jumpplus,
    kuragebunch,
    nicovideo,
    pocket,
    service,
    sixb,
    tonarinoyj,
    webry,
    yanmaga,
)
from scanlate.discovery.common import ProviderError

pytestmark = pytest.mark.api


@pytest.fixture(autouse=True)
def clear_discovery_cache():
    service.clear_cache()
    yield
    service.clear_cache()


def _item(**overrides: Any) -> dict[str, Any]:
    item = common.make_item(
        source="yanmaga",
        source_name="YanMaga",
        external_id="sample",
        title="サンプル作品",
        url="https://yanmaga.jp/comics/sample",
        description="Описание",
        genres=["ファンタジー", "アクション"],
        author="Автор",
        next_update="次回更新: 12/25",
        next_update_date="2026-12-25",
    )
    item.update(overrides)
    return item


def _nuxt_html(obj: Any) -> str:
    arr: list[Any] = [None]

    def encode(value: Any) -> Any:
        if isinstance(value, dict):
            index = len(arr)
            arr.append(None)
            arr[index] = {key: encode(item) for key, item in value.items()}
            return index
        if isinstance(value, list):
            index = len(arr)
            arr.append(None)
            arr[index] = [encode(item) for item in value]
            return index
        # В devalue-формате Nuxt даже примитивы лежат в общем массиве,
        # а в структурах хранятся только ссылки на их индексы.
        index = len(arr)
        arr.append(value)
        return index

    root_index = encode(obj)
    arr[0] = ["ShallowReactive", root_index]
    return (
        "<html><head><script id=\"__NUXT_DATA__\" type=\"application/json\">"
        + json.dumps(arr, ensure_ascii=False)
        + "</script></head><body></body></html>"
    )


def test_discovery_meta_and_validation(client):
    meta = client.get("/api/discovery/meta")
    assert meta.status_code == 200
    sources = {item["id"]: item for item in meta.json()["sources"]}
    assert set(sources) == {
        "yanmaga",
        "comicdays",
        "comicwalker",
        "pocket",
        "kuragebunch",
        "nicovideo",
        "webry",
        "6b",
        "jumpplus",
        "tonarinoyj",
    }
    assert all("официальный" in item["description"] or item["site_url"] for item in sources.values())
    assert sources["comicdays"]["site_url"] == "https://comic-days.com"
    assert sources["webry"]["site_url"] == "https://www.sunday-webry.com"
    assert len(sources["webry"]["feeds"]) > 1
    assert len(sources["webry"]["days"]) == 7
    assert len(sources["yanmaga"]["feeds"]) > 1
    assert len(sources["yanmaga"]["days"]) == 7
    assert sources["jumpplus"]["site_url"] == "https://shonenjumpplus.com"
    assert len(sources["jumpplus"]["feeds"]) > 1
    assert len(sources["jumpplus"]["days"]) == 7
    assert sources["tonarinoyj"]["site_url"] == "https://tonarinoyj.jp"
    assert len(sources["tonarinoyj"]["feeds"]) > 1

    assert client.get("/api/discovery/feed", params={"source": "unknown", "feed": "new"}).status_code == 400
    assert client.get("/api/discovery/feed", params={"source": "yanmaga", "feed": "unknown"}).status_code == 400
    assert (
        client.get(
            "/api/discovery/feed",
            params={"source": "yanmaga", "feed": "new", "kind": "unknown"},
        ).status_code
        == 400
    )
    assert (
        client.get(
            "/api/discovery/feed",
            params={"source": "yanmaga", "feed": "new", "sort": "unknown"},
        ).status_code
        == 400
    )
    assert (
        client.get(
            "/api/discovery/feed",
            params={"source": "yanmaga", "feed": "new", "day": "funday"},
        ).status_code
        == 400
    )
    assert client.get("/api/discovery/genres", params={"source": "unknown"}).status_code == 400


def test_discovery_feed_uses_cache_and_passes_filters(client, monkeypatch):
    calls: list[dict[str, Any]] = []

    def fake_fetch_feed(
        feed, *, genre="", kind="", query="", page=1, limit=24, refresh=False, sort="", day=""
    ):
        calls.append(
            {
                "feed": feed,
                "genre": genre,
                "kind": kind,
                "query": query,
                "page": page,
                "limit": limit,
                "refresh": refresh,
                "sort": sort,
                "day": day,
            }
        )
        return {
            "items": [_item()],
            "page": page,
            "limit": limit,
            "total": 31,
            "has_more": True,
        }

    monkeypatch.setattr(yanmaga, "fetch_feed", fake_fetch_feed)

    params = {
        "source": "yanmaga",
        "feed": "new",
        "genre": "ファンタジー",
        "q": "サンプル",
        "page": 2,
        "limit": 10,
        "sort": "latest",
        "day": "monday",
    }
    first = client.get("/api/discovery/feed", params=params)
    assert first.status_code == 200, first.text
    payload = first.json()
    assert payload["source_name"] == "YanMaga"
    assert payload["feed_name"] == "Новые тайтлы"
    assert payload["cached"] is False
    assert payload["has_more"] is True
    assert payload["items"][0]["title"] == "サンプル作品"
    assert calls == [
        {
            "feed": "new",
            "genre": "ファンタジー",
            "kind": "",
            "query": "サンプル",
            "page": 2,
            "limit": 10,
            "refresh": False,
            "sort": "latest",
            "day": "monday",
        }
    ]

    second = client.get("/api/discovery/feed", params=params)
    assert second.status_code == 200
    assert second.json()["cached"] is True
    assert len(calls) == 1

    refreshed = client.get("/api/discovery/feed", params={**params, "refresh": "true"})
    assert refreshed.status_code == 200
    assert refreshed.json()["cached"] is False
    assert len(calls) == 2
    assert calls[-1]["refresh"] is True


def test_discovery_genres_cached_and_provider_error(client, monkeypatch):
    calls = {"count": 0}

    def fake_genres(refresh=False):
        calls["count"] += 1
        return [{"id": "ファンタジー", "name": "ファンタジー"}]

    monkeypatch.setattr(yanmaga, "fetch_genres", fake_genres)
    first = client.get("/api/discovery/genres", params={"source": "yanmaga"})
    assert first.status_code == 200
    assert first.json()["items"][0]["name"] == "ファンタジー"
    second = client.get("/api/discovery/genres", params={"source": "yanmaga"})
    assert second.status_code == 200
    assert calls["count"] == 1

    def broken_genres(refresh=False):
        raise ProviderError("ComicWalker недоступен")

    monkeypatch.setattr(comicwalker, "fetch_genres", broken_genres)
    error = client.get("/api/discovery/genres", params={"source": "comicwalker"})
    assert error.status_code == 502
    assert "ComicWalker недоступен" in error.json()["detail"]


def test_yanmaga_parsing_cards_and_detail():
    list_html = """
    <div id="comic-episodes-newer">
      <a class="banner-link" href="/comics/test-work">
        <div class="title-card-wrapper">
          <div class="img-bg-wrapper" data-bg="https://cdn.example/cover.jpg"></div>
          <div class="text-wrapper"><h2>テスト作品</h2><p class="date">作者名</p></div>
        </div>
      </a>
    </div>
    """
    cards = yanmaga._parse_cards(list_html)
    assert len(cards) == 1
    assert cards[0]["title"] == "テスト作品"
    assert cards[0]["author"] == "作者名"
    assert cards[0]["cover_url"] == "https://cdn.example/cover.jpg"
    assert cards[0]["url"] == "https://yanmaga.jp/comics/test-work"

    detail_html = """
    <html><head>
      <meta property="og:description" content="Описание тайтла">
      <meta property="og:image" content="https://cdn.example/cover2.jpg">
    </head><body>
      <div class="detailv2-tag">
        <a class="ga-tag">#ファンタジー</a>
        <a class="ga-tag">#SF</a>
      </div>
      <div class="detailv2-link-note-next">次回更新: 12/25</div>
      <div class="mod-episode" data-count="12">
        <ul>
          <li class="mod-episode-item"><time>2025/07/22</time></li>
          <li class="mod-episode-item"><time>2025/08/20</time></li>
        </ul>
      </div>
    </body></html>
    """
    detail = yanmaga._parse_detail(detail_html)
    assert detail["description"] == "Описание тайтла"
    assert detail["cover_url"] == "https://cdn.example/cover2.jpg"
    assert detail["genres"] == ["ファンタジー", "SF"]
    assert detail["next_update"] == "次回更新: 12/25"
    assert detail["next_update_date"] == "2026-12-25" or detail["next_update_date"] == "2027-12-25"
    assert detail["chapters"] == 12
    assert detail["aired_on"] == "2025-07-22"
    assert detail["updated_at"] == "2025-08-20"


def test_yanmaga_ranking_panels_and_feed_sorting(monkeypatch):
    ranking_html = """
    <html><body>
      <a class="mod-ranking-v2-selector-button" aria-controls="nav-ranking1">総合</a>
      <a class="mod-ranking-v2-selector-button" aria-controls="nav-ranking2">オリジナル</a>
      <div id="nav-ranking1">
        <a class="mod-ranking-v2-link ga-top-ranking-item" href="/comics/first" data-name="Первая" data-rank="1">
          <h3 class="mod-ranking-v2-title">Первая</h3>
        </a>
        <a class="mod-ranking-v2-link ga-top-ranking-item" href="/comics/second" data-name="Вторая" data-rank="2">
          <h3 class="mod-ranking-v2-title">Вторая</h3>
        </a>
      </div>
      <div id="nav-ranking2">
        <a class="mod-ranking-v2-link ga-top-ranking-item" href="/comics/second" data-name="Вторая" data-rank="1">
          <h3 class="mod-ranking-v2-title">Вторая</h3>
        </a>
      </div>
    </body></html>
    """
    panels = yanmaga._parse_ranking(ranking_html)
    assert [item["title"] for item in panels["総合"]] == ["Первая", "Вторая"]
    assert panels["オリジナル"][0]["url"] == "https://yanmaga.jp/comics/second"

    catalog = [
        _item(
            external_id="first",
            title="Первая",
            url="https://yanmaga.jp/comics/first",
            aired_on="2026-01-01",
            updated_at="2026-01-10",
            chapters=5,
            genres=["Фэнтези"],
            day="monday",
            rank=2,
        ),
        _item(
            external_id="second",
            title="Вторая",
            url="https://yanmaga.jp/comics/second",
            aired_on="2026-02-01",
            updated_at="2026-02-10",
            chapters=2,
            genres=["Фэнтези"],
            day="tuesday",
            rank=1,
        ),
    ]
    monkeypatch.setattr(yanmaga, "_load_catalog", lambda refresh=False: catalog)
    by_air = yanmaga.fetch_feed("new", page=1, limit=10)
    assert [item["external_id"] for item in by_air["items"]] == ["second", "first"]
    by_rank = yanmaga.fetch_feed("all", sort="ranking", page=1, limit=10)
    assert [item["external_id"] for item in by_rank["items"]] == ["second", "first"]
    by_last = yanmaga.fetch_feed("all", sort="latest", page=1, limit=10)
    assert [item["external_id"] for item in by_last["items"]] == ["second", "first"]
    only_monday = yanmaga.fetch_feed("all", day="monday", page=1, limit=10)
    assert [item["external_id"] for item in only_monday["items"]] == ["first"]

    monkeypatch.setattr(
        yanmaga,
        "_load_rankings",
        lambda refresh=False: {
            "総合": [
                {"url": "https://yanmaga.jp/comics/second", "title": "Вторая", "rank": 1},
                {"url": "https://yanmaga.jp/comics/first", "title": "Первая", "rank": 2},
            ]
        },
    )
    monkeypatch.setattr(
        yanmaga,
        "_load_base",
        lambda refresh=False: {
            "cards": [
                {"url": "https://yanmaga.jp/comics/first", "title": "Первая"},
                {"url": "https://yanmaga.jp/comics/second", "title": "Вторая"},
            ],
            "overall_ranks": {"https://yanmaga.jp/comics/second": 1},
        },
    )
    monkeypatch.setattr(yanmaga, "_load_details", lambda urls, refresh=False: {})
    ranking_feed = yanmaga.fetch_feed("ranking", page=1, limit=10)
    assert [item["external_id"] for item in ranking_feed["items"]] == ["second", "first"]
    assert ranking_feed["items"][0]["rank"] == 1


def test_comicwalker_genres_and_local_filter(monkeypatch):
    work = {
        "genre": {"name": "青年"},
        "subGenre": {"name": "ギャグ・コメディ"},
        "tags": [{"name": "現代"}, {"name": "青年"}],
    }
    assert comicwalker._genres_from_work(work) == ["青年", "ギャグ・コメディ", "現代"]

    catalog = [
        _item(
            id="comicwalker:A",
            source="comicwalker",
            source_name="ComicWalker",
            external_id="A",
            title="Первая",
            genres=["青年", "Фэнтези"],
            kind="manga",
        ),
        _item(
            id="comicwalker:B",
            source="comicwalker",
            source_name="ComicWalker",
            external_id="B",
            title="Вторая",
            genres=["青年"],
            kind="one_shot",
        ),
    ]
    monkeypatch.setattr(comicwalker, "_load_catalog", lambda refresh=False: catalog)
    monkeypatch.setattr(comicwalker, "fetch_genres", lambda refresh=False: [])
    result = comicwalker.fetch_feed("new", genre="Фэнтези", kind="manga", query="перв", page=1, limit=24)
    assert result["total"] == 1
    assert result["items"][0]["external_id"] == "A"
    assert result["has_more"] is False


def test_pocket_nuxt_parsing():
    html = _nuxt_html(
        {
            "data": {
                "query": {
                    "genre_list": [
                        {"genre_id": 1, "genre_name": "恋愛・ラブコメ"},
                        {"genre_id": 8, "genre_name": "アクション・バトル"},
                    ],
                    "title_list": [
                        {
                            "title_id": 3405,
                            "title_name": "Новый тайтл",
                            "thumbnail_rect_image_url": "https://cdn.example/p.jpg",
                            "short_introduction_text": "Кратко",
                            "author_list": ["Автор"],
                            "magazine_category": 1,
                        }
                    ],
                }
            }
        }
    )
    titles, genre_map = pocket._series_page_data(html)
    assert titles[0]["title_id"] == 3405
    assert genre_map == {"1": "恋愛・ラブコメ", "8": "アクション・バトル"}

    detail_html = _nuxt_html(
        {
            "data": {
                "title": {
                    "title_id": 3405,
                    "title_name": "Новый тайтл",
                    "genre_id_list": [1, 8],
                    "next_updated_text": "次回無料更新は12/25(金曜)予定です。",
                    "introduction_text": "Полное описание",
                    "thumbnail_rect_image_url": "https://cdn.example/detail.jpg",
                    "total_episode_count": 2,
                    "author_text": "Автор",
                },
                "episodes": [
                    {"episode_id": 1, "start_time": "2026-12-14 00:00:00"},
                    {"episode_id": 2, "start_time": "2026-12-21 00:00:00"},
                ],
            }
        }
    )
    detail = pocket._parse_title_detail(detail_html)
    assert detail["aired_on"] == "2026-12-14"
    assert detail["title_data"]["genre_id_list"] == [1, 8]
    assert detail["title_data"]["next_updated_text"].startswith("次回無料更新")
    assert pocket._service_hash({"title_id_list": "3396"}) == (
        "5dac81b2a6de5088a193dcb13127813e71a9383374ce84a7b2a82bcf50f2e02f"
        "9f6d64717ad1ffda9a306a12eec7e247739bc3a814d4a4ed1f5a83c580a2d98b"
    )


def test_webry_parsing_series_and_ranking_pages():
    series_html = """
    <html><body>
      <div class="series-section">
        <h3 class="series-section-title series-monday">月曜日の作品</h3>
        <ul class="webry-series-list">
          <li class="webry-series-item test-series">
            <a class="webry-series-item-link" href="https://www.sunday-webry.com/episode/111">
              <div class="js-scheduled-element series-badge" data-datetime="2026-12-13T15:00:00Z">
                <span>更新！</span>
              </div>
              <div class="thumb-wrapper">
                <img data-src="https://cdn-scissors.gigaviewer.com/image/scale/a/enlarge=0/https%3A%2F%2Fcdn-img.www.sunday-webry.com%2Fpublic%2Fseries-thumbnail%2F9001-abc%3F1" src="spacer.png" />
              </div>
              <p class="label">サンデーうぇぶり</p>
              <h4 class="series-title">Новый сериал</h4>
              <p class="author">Автор</p>
              <p class="series-short-description">Краткое описание</p>
            </a>
            <div class="episode-link-wrapper">
              <a class="episode-link first" href="https://www.sunday-webry.com/episode/111">初めから</a>
              <a class="episode-link test-series-read-latest" href="https://www.sunday-webry.com/episode/222">最新話へ</a>
            </div>
          </li>
        </ul>
      </div>
      <div class="series-section">
        <h3 class="series-section-title">連載終了</h3>
        <ul class="webry-series-list">
          <li class="webry-series-item">
            <a class="webry-series-item-link" href="https://www.sunday-webry.com/episode/333">
              <div class="thumb-wrapper">
                <img data-src="https://cdn-scissors.gigaviewer.com/image/scale/b/enlarge=0/https%3A%2F%2Fcdn-img.www.sunday-webry.com%2Fpublic%2Fseries-sub-thumbnail-vertical-with-logo%2F9002-def" src="spacer.png" />
              </div>
              <h4 class="series-title">Завершённый сериал</h4>
              <p class="author">Другой автор</p>
            </a>
            <div class="episode-link-wrapper">
              <a class="episode-link first" href="https://www.sunday-webry.com/episode/333">作品を読む</a>
            </div>
          </li>
        </ul>
      </div>
    </body></html>
    """
    cards = webry._parse_series_page(series_html)
    assert len(cards) == 2
    first = cards[0]
    assert first["id"] == "9001"
    assert first["title"] == "Новый сериал"
    assert first["author"] == "Автор"
    assert first["description"] == "Краткое описание"
    assert first["day"] == "monday"
    assert first["status"] == "ongoing"
    assert first["status_name"] == "Выходит"
    assert first["publisher"] == "サンデーうぇぶり"
    # 2026-12-13T15:00:00Z — это уже 14 декабря по японскому времени.
    assert first["updated_at"] == "2026-12-14"
    assert first["latest_url"] == "https://www.sunday-webry.com/episode/222"
    assert cards[1]["id"] == "9002"
    assert cards[1]["day"] is None
    assert cards[1]["status"] == "completed"
    assert cards[1]["status_name"] == "Завершён"
    assert cards[1]["latest_url"] is None

    ranking_html = """
    <html><body>
      <section class="top-ranking">
        <div class="ranking-wrapper">
          <ul>
            <li>
              <a href="https://www.sunday-webry.com/episode/111">
                <div class="thumb-wrapper">
                  <img data-src="https://cdn-scissors.gigaviewer.com/image/scale/a/enlarge=0/https%3A%2F%2Fcdn-img.www.sunday-webry.com%2Fpublic%2Fseries-thumbnail%2F9001-abc" />
                </div>
                <h4><span>Новый сериал</span></h4>
                <p class="author">Автор</p>
              </a>
            </li>
          </ul>
        </div>
      </section>
    </body></html>
    """
    ranking = webry._parse_ranking_page(ranking_html)
    assert len(ranking) == 1
    assert ranking[0]["id"] == "9001"
    assert ranking[0]["rank"] == 1
    assert ranking[0]["title"] == "Новый сериал"


def test_webry_detail_page_parsing():
    detail_html = """
    <html><head>
      <meta property="og:description" content="Полное описание сериала" />
      <script id="episode-json" type="application/json">
        {"readableProduct": {"publishedAt": "2022-01-11T15:00:00Z", "series": {"title": "Сериал"}}}
      </script>
    </head></html>
    """
    detail = webry._parse_detail_page(detail_html)
    assert detail["aired_on"] == "2022-01-12"
    assert detail["description"] == "Полное описание сериала"
    assert detail["series_title"] == "Сериал"


def test_webry_feed_sorting_filters_and_ranking(monkeypatch):
    catalog = [
        _item(
            id="webry:9001",
            source="webry",
            source_name="Sunday Webry",
            external_id="9001",
            title="Новая",
            url="https://www.sunday-webry.com/episode/111",
            aired_on="2026-02-01",
            updated_at="2026-12-14",
            day="monday",
            rank=2,
        ),
        _item(
            id="webry:9002",
            source="webry",
            source_name="Sunday Webry",
            external_id="9002",
            title="Старая",
            url="https://www.sunday-webry.com/episode/333",
            aired_on="2022-01-12",
            updated_at="2026-12-10",
            day="friday",
            rank=1,
        ),
    ]
    monkeypatch.setattr(webry, "_load_catalog", lambda refresh=False: catalog)
    monkeypatch.setattr(
        webry,
        "_load_home",
        lambda refresh=False: {
            "ranking": [
                {"id": "9002", "rank": 1, "title": "Старая", "url": catalog[1]["url"]},
                {"id": "9001", "rank": 2, "title": "Новая", "url": catalog[0]["url"]},
            ]
        },
    )

    new_feed = webry.fetch_feed("new", page=1, limit=10)
    assert [item["external_id"] for item in new_feed["items"]] == ["9001", "9002"]
    latest_feed = webry.fetch_feed("all", page=1, limit=10)
    assert [item["external_id"] for item in latest_feed["items"]] == ["9001", "9002"]
    by_rank = webry.fetch_feed("all", sort="ranking", page=1, limit=10)
    assert [item["external_id"] for item in by_rank["items"]] == ["9002", "9001"]
    by_day = webry.fetch_feed("all", day="friday", page=1, limit=10)
    assert [item["external_id"] for item in by_day["items"]] == ["9002"]
    by_query = webry.fetch_feed("all", query="нов", page=1, limit=10)
    assert [item["external_id"] for item in by_query["items"]] == ["9001"]

    ranking_feed = webry.fetch_feed("ranking", page=1, limit=10)
    assert [item["external_id"] for item in ranking_feed["items"]] == ["9002", "9001"]
    assert ranking_feed["items"][0]["rank"] == 1
    assert webry.fetch_feed("ranking", page=1, limit=10)["total"] == 2


def test_kuragebunch_parsing_new_serials():
    html = """
    <html><body>
      <a class="episode-link force-first-episode" href="https://kuragebunch.com/episode/123">
        <div class="episode-link-thumb">
          <div class="badge-status 新連載"><span>新連載</span></div>
          <img data-src="https://cdn.example/cover.jpg" src="spacer.png" />
        </div>
        <div class="episode-link-title"><h4>Новый сериал</h4><h5>Автор</h5></div>
        <div class="information-container">
          <div class="free-episode-status">2話無料</div>
          <div class="future-episode"><span>次回</span><span>：</span>01月19日</div>
        </div>
      </a>
      <a class="episode-link" href="https://kuragebunch.com/episode/456">
        <div class="badge-status">更新</div>
        <h4>Не новый</h4>
      </a>
    </body></html>
    """
    cards = kuragebunch._parse_new_serials(html)
    assert len(cards) == 1
    assert cards[0]["title"] == "Новый сериал"
    assert cards[0]["cover_url"] == "https://cdn.example/cover.jpg"
    assert cards[0]["next_update"] == "次回 ： 01月19日"
    parsed = common.parse_month_day(cards[0]["next_update"])
    assert parsed is not None and parsed.endswith("-01-19")


def test_jumpplus_parsing_and_feed(monkeypatch):
    series_html = """
    <html><body>
      <h2 class="series-list-date-week monday">月曜日</h2>
      <ul class="series-list">
        <li class="series-list-item">
          <a href="https://shonenjumpplus.com/episode/111">
            <div class="series-list-thumb">
              <img data-src="https://cdn.example/cover1.jpg" src="spacer.png" />
            </div>
            <p class="series-list-tagline">Коротко 1</p>
            <h2 class="series-list-title">Первый</h2>
            <h3 class="series-list-author">Автор 1</h3>
          </a>
        </li>
      </ul>
      <h2 class="series-list-date-week tuesday">火曜日</h2>
      <ul class="series-list">
        <li class="series-list-item">
          <a href="https://shonenjumpplus.com/episode/111">
            <h2 class="series-list-title">Дубликат</h2>
          </a>
        </li>
        <li class="series-list-item">
          <a href="https://shonenjumpplus.com/episode/222">
            <div class="series-list-thumb">
              <img data-src="https://cdn.example/cover2.jpg" src="spacer.png" />
            </div>
            <p class="series-list-tagline">Коротко 2</p>
            <h2 class="series-list-title">Второй</h2>
            <h3 class="series-list-author">Автор 2</h3>
          </a>
        </li>
      </ul>
    </body></html>
    """
    cards = jumpplus._parse_series_page(series_html)
    assert len(cards) == 2
    assert cards[0]["id"] == "111"
    assert cards[0]["title"] == "Первый"
    assert cards[0]["author"] == "Автор 1"
    assert cards[0]["description"] == "Коротко 1"
    assert cards[0]["cover_url"] == "https://cdn.example/cover1.jpg"
    assert cards[0]["day"] == "monday"
    assert cards[1]["day"] == "tuesday"

    detail_html = """
    <html><head>
      <meta property="og:image" content="https://cdn.example/cover-big.jpg" />
      <meta property="og:description"
        content="&lt;毎週月曜更新！最新3話無料&gt;Полное описание [JC1]" />
      <script id="episode-json" type="application/json">
        {"readableProduct": {"id": "111", "publishedAt": "2026-03-29T15:00:00Z",
          "series": {"id": "9001", "title": "Первый"}}}
      </script>
    </head></html>
    """
    detail = jumpplus._parse_episode_detail(detail_html)
    assert detail["series_id"] == "9001"
    assert detail["aired_on"] == "2026-03-30"
    assert detail["schedule"] == "毎週月曜更新！最新3話無料"
    assert detail["description"] == "Полное описание [JC1]"
    assert detail["cover_url"] == "https://cdn.example/cover-big.jpg"

    ranking_html = """
    <ul>
      <li class="js-total-ranking-list">
        <a href="https://shonenjumpplus.com/episode/111">
          <img src="https://cdn.example/rank1.jpg" />
          <h3 class="total-ranking-item-title-pc">Первый</h3>
          <h4 class="total-ranking-item-author-pc">Автор 1</h4>
        </a>
      </li>
    </ul>
    """
    ranking = jumpplus._parse_ranking_page(ranking_html)
    assert len(ranking) == 1
    assert ranking[0]["title"] == "Первый"
    assert ranking[0]["rank"] == 1
    assert ranking[0]["cover_url"] == "https://cdn.example/rank1.jpg"

    catalog = [
        _item(
            id="jumpplus:9001",
            source="jumpplus",
            source_name="Shonen Jump+",
            external_id="9001",
            title="Первый",
            url="https://shonenjumpplus.com/episode/111",
            aired_on="2026-03-30",
            updated_at="2026-12-27",
            day="monday",
            kind="manga",
        ),
        _item(
            id="jumpplus:9002",
            source="jumpplus",
            source_name="Shonen Jump+",
            external_id="9002",
            title="Второй",
            url="https://shonenjumpplus.com/episode/222",
            aired_on="2026-12-14",
            updated_at="2026-12-20",
            day="tuesday",
            kind="manga",
        ),
    ]
    oneshots = [
        _item(
            id="jumpplus:333",
            source="jumpplus",
            source_name="Shonen Jump+",
            external_id="333",
            title="Ваншот",
            url="https://shonenjumpplus.com/episode/333",
            kind="one_shot",
        )
    ]
    monkeypatch.setattr(jumpplus, "_load_ongoing", lambda refresh=False: catalog)
    monkeypatch.setattr(
        jumpplus,
        "_load_ranking",
        lambda refresh=False: [
            {"id": "111", "url": catalog[1]["url"], "title": catalog[1]["title"], "rank": 1}
        ],
    )
    monkeypatch.setattr(jumpplus, "_load_oneshots", lambda refresh=False: oneshots)

    newest = jumpplus.fetch_feed("new", page=1, limit=10)
    assert [item["external_id"] for item in newest["items"]] == ["9002", "9001"]
    latest = jumpplus.fetch_feed("all", sort="latest", page=1, limit=10)
    assert [item["external_id"] for item in latest["items"]] == ["9001", "9002"]
    by_day = jumpplus.fetch_feed("all", day="monday", page=1, limit=10)
    assert [item["external_id"] for item in by_day["items"]] == ["9001"]
    by_query = jumpplus.fetch_feed("all", query="второй", page=1, limit=10)
    assert [item["external_id"] for item in by_query["items"]] == ["9002"]
    by_kind = jumpplus.fetch_feed("one_shot", kind="one_shot", page=1, limit=10)
    assert [item["external_id"] for item in by_kind["items"]] == ["333"]
    ranking_feed = jumpplus.fetch_feed("ranking", page=1, limit=10)
    assert ranking_feed["items"][0]["external_id"] == "9002"
    assert ranking_feed["items"][0]["rank"] == 1


def test_tonarinoyj_parsing_and_feed(monkeypatch):
    series_html = """
    <html><body>
      <h2 class="series-title ongoing" id="連載中">連載中</h2>
      <ul class="series-table-list">
        <li class="subpage-table-list-item" id="series-9001">
          <a href="https://tonarinoyj.jp/episode/111">
            <div class="subpage-image-wrapper">
              <img data-src="https://cdn.example/cover1.jpg" src="spacer.png" />
            </div>
            <p class="description"><span>Описание 1</span></p>
            <h4 class="title">Первый тайтл</h4>
            <p class="author">Автор 1</p>
          </a>
          <ul class="episode-link-container">
            <li class="link-first-episode"><a href="https://tonarinoyj.jp/episode/111">第1話へ</a></li>
            <li class="link-latest"><a href="https://tonarinoyj.jp/episode/112">最新話へ</a></li>
          </ul>
        </li>
      </ul>
      <h2 class="series-title ongoing" id="完結作品">完結作品</h2>
      <ul class="series-table-list">
        <li class="subpage-table-list-item" id="series-9002">
          <a href="https://tonarinoyj.jp/episode/221">
            <h4 class="title">Второй тайтл</h4>
            <p class="author">Автор 2</p>
          </a>
        </li>
      </ul>
    </body></html>
    """
    cards = tonarinoyj._parse_series_page(series_html, kind="manga")
    assert len(cards) == 2
    assert cards[0]["id"] == "9001"
    assert cards[0]["title"] == "Первый тайтл"
    assert cards[0]["author"] == "Автор 1"
    assert cards[0]["description"] == "Описание 1"
    assert cards[0]["cover_url"] == "https://cdn.example/cover1.jpg"
    assert cards[0]["latest_url"] == "https://tonarinoyj.jp/episode/112"
    assert cards[0]["status"] == "ongoing"
    assert cards[1]["status"] == "completed"

    oneshot_html = """
    <html><body>
      <ul class="series-table-list">
        <li class="subpage-table-list-item" id="series-333">
          <a href="https://tonarinoyj.jp/episode/333">
            <h4 class="title">Ваншот</h4>
            <p class="author">Автор 3</p>
          </a>
        </li>
      </ul>
    </body></html>
    """
    oneshot_cards = tonarinoyj._parse_series_page(oneshot_html, kind="one_shot")
    assert oneshot_cards[0]["kind"] == "one_shot"
    assert oneshot_cards[0]["status_name"] == "Ваншот"

    detail_html = """
    <html><head>
      <meta property="og:image" content="https://cdn.example/cover-big.jpg" />
      <meta property="og:description" content="Описание тайтла" />
      <script id="episode-json" type="application/json">
        {"readableProduct": {"id": "111", "publishedAt": "2026-03-29T15:00:00Z",
          "series": {"id": "9001", "title": "Первый тайтл"}}}
      </script>
    </head></html>
    """
    detail = tonarinoyj._parse_episode_detail(detail_html)
    assert detail["series_id"] == "9001"
    assert detail["aired_on"] == "2026-03-30"
    assert detail["description"] == "Описание тайтла"
    assert detail["cover_url"] == "https://cdn.example/cover-big.jpg"

    ranking_html = """
    <div class="koma-stream-ranking-list">
      <ul class="koma-stream-ranking-list-block first-block">
        <li><a href="/episode/111" style="background-image:url(https://cdn.example/rank1.jpg);"><span>Первый тайтл</span></a></li>
      </ul>
    </div>
    """
    ranking = tonarinoyj._parse_ranking_page(ranking_html)
    assert len(ranking) == 1
    assert ranking[0]["title"] == "Первый тайтл"
    assert ranking[0]["url"] == "https://tonarinoyj.jp/episode/111"
    assert ranking[0]["cover_url"] == "https://cdn.example/rank1.jpg"
    assert ranking[0]["rank"] == 1

    catalog = [
        _item(
            id="tonarinoyj:9001",
            source="tonarinoyj",
            source_name="Tonari no Young Jump",
            external_id="9001",
            title="Первый тайтл",
            url="https://tonarinoyj.jp/episode/111",
            aired_on="2026-03-30",
            updated_at="2026-12-27",
            kind="manga",
            status="ongoing",
        ),
        _item(
            id="tonarinoyj:9002",
            source="tonarinoyj",
            source_name="Tonari no Young Jump",
            external_id="9002",
            title="Второй тайтл",
            url="https://tonarinoyj.jp/episode/221",
            aired_on="2026-02-01",
            updated_at="2026-11-20",
            kind="manga",
            status="ongoing",
        ),
        _item(
            id="tonarinoyj:9100",
            source="tonarinoyj",
            source_name="Tonari no Young Jump",
            external_id="9100",
            title="Завершённый тайтл",
            url="https://tonarinoyj.jp/episode/901",
            kind="manga",
            status="completed",
        ),
    ]
    oneshots = [
        _item(
            id="tonarinoyj:333",
            source="tonarinoyj",
            source_name="Tonari no Young Jump",
            external_id="333",
            title="Ваншот",
            url="https://tonarinoyj.jp/episode/333",
            kind="one_shot",
        )
    ]
    monkeypatch.setattr(tonarinoyj, "_load_series", lambda refresh=False: catalog)
    monkeypatch.setattr(tonarinoyj, "_load_oneshots", lambda refresh=False: oneshots)
    monkeypatch.setattr(
        tonarinoyj,
        "_load_ranking",
        lambda refresh=False: [
            {"id": "112", "url": "https://tonarinoyj.jp/episode/112", "title": "Второй тайтл", "rank": 1}
        ],
    )

    newest = tonarinoyj.fetch_feed("new", page=1, limit=10)
    assert [item["external_id"] for item in newest["items"]] == ["9001", "9002"]
    latest = tonarinoyj.fetch_feed("all", sort="latest", page=1, limit=10)
    assert [item["external_id"] for item in latest["items"]] == ["9001", "9002", "9100"]
    finished = tonarinoyj.fetch_feed("finished", page=1, limit=10)
    assert [item["external_id"] for item in finished["items"]] == ["9100"]
    by_query = tonarinoyj.fetch_feed("new", query="второй", page=1, limit=10)
    assert [item["external_id"] for item in by_query["items"]] == ["9002"]
    by_kind = tonarinoyj.fetch_feed("one_shot", kind="one_shot", page=1, limit=10)
    assert [item["external_id"] for item in by_kind["items"]] == ["333"]
    ranking_feed = tonarinoyj.fetch_feed("ranking", page=1, limit=10)
    assert ranking_feed["items"][0]["external_id"] == "9002"
    assert ranking_feed["items"][0]["rank"] == 1


def test_nicovideo_parsing_items():
    html = """
    <div id="mg_main_column" data-count="123">
      <div id="comic_list">
        <li class="mg_item">
          <span class="mg_date"><span class="date created">2026/12/17 開始</span></span>
          <div class="mg_thumb_img"><img src="https://cdn.example/thumb.jpg" /></div>
          <div class="mg_body">
            <div class="title"><a href="/comic/87995?track=list">Новый сериал</a></div>
            <div class="description">Описание сериала</div>
          </div>
          <div class="mg_description_header">
            <a class="category" href="/manga/list?category=josei">[女性マンガ]</a>
          </div>
          <span class="mg_author">作者:てるちゃん</span>
          <div class="mg_status__inner">1話 無料</div>
        </li>
        <li class="mg_item">
          <span class="mg_date"><span class="date created">2026/12/16 開始</span></span>
          <div class="mg_body">
            <div class="title"><a href="/comic/87891">【読切】Ваншот</a></div>
            <div class="description">Описание ваншота</div>
          </div>
          <a class="category">[青年マンガ]</a>
          <span class="mg_author">作者:Автор</span>
        </li>
      </div>
    </div>
    """
    items, total = nicovideo._parse_items(html)
    assert total == 123
    assert len(items) == 2
    first = items[0]
    assert first["title"] == "Новый сериал"
    assert first["url"] == "https://sp.manga.nicovideo.jp/comic/87995"
    assert first["cover_url"] == "https://cdn.example/thumb.jpg"
    assert first["description"] == "Описание сериала"
    assert first["genres"] == ["女性マンガ"]
    assert first["author"] == "てるちゃん"
    assert first["aired_on"] == "2026-12-17"
    assert first["chapters"] == 1
    assert first["kind"] == "manga"
    assert items[1]["kind"] == "one_shot"
    assert items[1]["status_name"] == "Ваншот"


def test_nicovideo_pagination_stays_available_after_kind_filter(monkeypatch):
    cards = []
    for index in range(20):
        is_one_shot = index < 2
        title = "【読切】Ваншот" if is_one_shot else f"Манга {index}"
        cards.append(
            f"""
            <li class="mg_item">
              <span class="mg_date"><span class="date created">2026/12/17 開始</span></span>
              <div class="mg_body">
                <div class="title"><a href="/comic/{1000 + index}">{title}</a></div>
              </div>
            </li>
            """
        )
    html = (
        '<div id="mg_main_column" data-count="123"><div id="comic_list">'
        + "".join(cards)
        + "</div></div>"
    )
    monkeypatch.setattr(nicovideo, "get_text", lambda url, referer=None: html)
    page1 = nicovideo.fetch_feed("new", kind="one_shot", page=1)
    assert len(page1["items"]) == 2
    assert page1["has_more"] is True
    assert page1["total"] is None

    page_last = nicovideo.fetch_feed("new", kind="one_shot", page=7)
    assert page_last["has_more"] is False

    monkeypatch.setattr(
        nicovideo,
        "get_text",
        lambda url, referer=None: '<div id="mg_main_column" data-count="123"><div id="comic_list"></div></div>',
    )
    empty_page = nicovideo.fetch_feed("new", kind="manga", page=2)
    assert empty_page["items"] == []
    assert empty_page["has_more"] is True


def test_comicdays_parsing():
    encoded_id = "U2VyaWVzOjEyMzQ1"
    assert comicdays._decode_series_id(encoded_id) == "12345"

    series_html = """
    <section class="daily" id="monday">
      <ul class="daily-series week">
        <li class="daily-series-item" data-series-id="12345">
          <div class="daily-series-thumb">
            <a href="https://comic-days.com/episode/555"><img data-src="https://cdn.example/cover.jpg" src="spacer.png"/></a>
          </div>
          <div class="daily-series-title-container">
            <h4 class="daily-series-title">Название</h4>
            <h5 class="daily-series-author">Автор</h5>
            <p class="daily-series-tagline">Описание</p>
            <ul class="daily-series-episode-link-list">
              <li><a href="https://comic-days.com/episode/555">1話から</a></li>
              <li><a href="https://comic-days.com/episode/777">無料最新話</a></li>
            </ul>
          </div>
        </li>
      </ul>
    </section>
    """
    cards = comicdays._parse_series_page(series_html)
    assert len(cards) == 1
    assert cards[0]["id"] == "12345"
    assert cards[0]["title"] == "Название"
    assert cards[0]["day"] == "monday"
    assert cards[0]["first_episode_url"] == "https://comic-days.com/episode/555"
    assert cards[0]["cover_url"] == "https://cdn.example/cover.jpg"

    yomikiri_html = """
    <a class="yomikiri-link" href="https://comic-days.com/episode/999">
      <span class="yomikiri-label-date">2026年12月15日</span>
      <div class="yomikiri-link-title"><h4>Ваншот</h4><h5>Автор</h5></div>
      <img src="https://cdn.example/y.jpg"/>
      <div class="yomikiri-read-link"><span>モーニング</span></div>
    </a>
    """
    shorts = comicdays._parse_yomikiri_page(yomikiri_html)
    assert len(shorts) == 1
    assert shorts[0]["id"] == "999"
    assert shorts[0]["date"] == "2026-12-15"
    assert shorts[0]["publisher"] == "モーニング"

    ranking_data = {
        "all": {
            "series": {
                "edges": [
                    {
                        "node": {
                            "id": "U2VyaWVzOjEyMzQ1",
                            "title": "Название",
                            "shortDescription": "Описание",
                            "firstEpisode": {"permalink": "https://comic-days.com/episode/555"},
                        }
                    }
                ]
            }
        },
        "genres": [
            {
                "name": "アクション",
                "series": {
                    "edges": [
                        {
                            "node": {
                                "id": "U2VyaWVzOjEyMzQ1",
                                "title": "Название",
                                "firstEpisode": {"permalink": "https://comic-days.com/episode/555"},
                            }
                        }
                    ]
                },
            }
        ],
    }
    ranking_html = (
        '<html><head><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps({"props": {"pageProps": {"data": ranking_data}}}, ensure_ascii=False)
        + "</script></head></html>"
    )
    parsed = comicdays._parse_ranking_page(ranking_html)
    assert parsed["panels"]["ranking"][0]["id"] == "12345"
    assert parsed["series_genres"]["12345"] == {"アクション"}


def test_comicdays_feed_sorting_and_filters(monkeypatch):
    catalog = [
        _item(
            id="comicdays:1",
            source="comicdays",
            source_name="Comic DAYS",
            external_id="1",
            title="Первая",
            url="https://comic-days.com/episode/1",
            aired_on="2026-01-01",
            updated_at="2026-03-10",
            chapters=3,
            genres=["アクション"],
            kind="manga",
            day="monday",
            rank=2,
        ),
        _item(
            id="comicdays:2",
            source="comicdays",
            source_name="Comic DAYS",
            external_id="2",
            title="Ваншот",
            url="https://comic-days.com/episode/2",
            aired_on="2026-02-01",
            updated_at="2026-02-01",
            chapters=1,
            genres=["アクション"],
            kind="one_shot",
            rank=1,
        ),
    ]
    monkeypatch.setattr(comicdays, "_load_catalog", lambda refresh=False: catalog)
    monkeypatch.setattr(
        comicdays,
        "_load_rankings",
        lambda refresh=False: {
            "panels": {
                "ranking": [
                    {"id": "2", "url": "https://comic-days.com/episode/2"},
                    {"id": "1", "url": "https://comic-days.com/episode/1"},
                ]
            },
            "genres": {},
            "series_genres": {},
            "nodes_by_id": {},
        },
    )
    ranking_feed = comicdays.fetch_feed("ranking", page=1, limit=10)
    assert [item["external_id"] for item in ranking_feed["items"]] == ["2", "1"]
    newest = comicdays.fetch_feed("all", sort="newest", page=1, limit=10)
    assert [item["external_id"] for item in newest["items"]] == ["2", "1"]
    latest = comicdays.fetch_feed("all", sort="latest", page=1, limit=10)
    assert [item["external_id"] for item in latest["items"]] == ["1", "2"]
    one_shots = comicdays.fetch_feed("all", kind="one_shot", page=1, limit=10)
    assert [item["external_id"] for item in one_shots["items"]] == ["2"]
    by_rank = comicdays.fetch_feed("all", sort="ranking", page=1, limit=10)
    assert [item["external_id"] for item in by_rank["items"]] == ["2", "1"]
