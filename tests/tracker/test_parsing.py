from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from scanlate.tracker.importer import parse_ongoing_text
from scanlate.tracker.parsing import (
    detect_platform,
    infer_upcoming_month_day,
    is_final_chapter_label,
    make_manual_label,
    normalize_source_url,
    parse_chapter_number,
)

pytestmark = pytest.mark.unit


def test_parse_chapter_number_variants():
    assert parse_chapter_number("第１話　せいこう") == 1.0
    assert parse_chapter_number("第１２．５話") == 12.5
    assert parse_chapter_number("【14話】サンプル") == 14.0
    assert parse_chapter_number("Глава 7 — Название") == 7.0
    assert parse_chapter_number("Chapter 12.5") == 12.5
    assert parse_chapter_number("【最終話】サンプル") is None
    assert parse_chapter_number("後日談 テスト") is None
    assert parse_chapter_number("単行本宣伝話") is None
    # Разбитые на части главы не должны схлопываться в один номер.
    assert parse_chapter_number("第１２話①") == 12.01
    assert parse_chapter_number("第１２話②") == 12.02
    assert parse_chapter_number("Глава 7 — Финал") == 7.0
    assert parse_chapter_number("第5話 後編") == 5.03
    # Magazine Pocket: «【#2-1】» и «【#2-2】» — части одной главы.
    assert parse_chapter_number("【#1】") == 1.0
    assert parse_chapter_number("【#2-1】") == 2.01
    assert parse_chapter_number("【#2-2】") == 2.02
    # Shonen Jump+: «15話» без префикса «第».
    assert parse_chapter_number("15話") == 15.0
    assert parse_chapter_number("第1179話 〝ネロナ・イム降臨〟") == 1179.0
    assert parse_chapter_number("イラスト回") is None


def test_final_chapter_label_detection():
    assert is_final_chapter_label("【最終話】翼がいないとがんばれない")
    assert is_final_chapter_label("#最終話 若葉さんちの青い恋")
    assert is_final_chapter_label("第100話 最終回")
    assert is_final_chapter_label("Final Chapter")
    assert not is_final_chapter_label("【単行本宣伝話】「コミックスが出るからがんばる」")
    assert not is_final_chapter_label("第14話")
    assert not is_final_chapter_label(None)


def test_manual_label():
    assert make_manual_label(12.5, "Пляж") == "Глава 12.5 — Пляж"
    assert make_manual_label(3.0) == "Глава 3"
    assert make_manual_label(None, "Экстра") == "Экстра"


def test_platform_and_url_normalization():
    assert detect_platform("https://yanmaga.jp/comics/test") == "yanmaga"
    assert detect_platform("https://comic-walker.com/detail/KC_000001_S?episodeType=first") == "comicwalker"
    assert detect_platform("https://sp.manga.nicovideo.jp/comic/10001") == "nicovideo"
    assert detect_platform("https://pocket.shonenmagazine.com/title/01001/episode/100001") == "pocket"
    assert detect_platform("https://6b-manga.com/read/01M8ZW1DNRRCMEAVY43NJYX1ZK") == "6b"
    assert detect_platform("https://shonenjumpplus.com/episode/14369603304938009871") == "jumpplus"
    assert detect_platform("https://example.com/manga") == "other"

    assert (
        normalize_source_url("https://pocket.shonenmagazine.com/title/01001/episode/100001")
        == "https://pocket.shonenmagazine.com/title/01001"
    )
    assert (
        normalize_source_url("https://sp.manga.nicovideo.jp/comic/10001?foo=1")
        == "https://sp.manga.nicovideo.jp/comic/10001"
    )
    assert (
        normalize_source_url("https://comic-walker.com/detail/KC_000001_S?episodeType=first")
        == "https://comic-walker.com/detail/KC_000001_S"
    )
    assert (
        normalize_source_url("https://6b-manga.com/w/01M8ZW1DMXKEZD3E2EN4G5TX8E/?foo=1")
        == "https://6b-manga.com/w/01M8ZW1DMXKEZD3E2EN4G5TX8E"
    )
    assert (
        normalize_source_url("https://6b-manga.com/read/01M8ZW1DNRRCMEAVY43NJYX1ZK")
        == "https://6b-manga.com/read/01M8ZW1DNRRCMEAVY43NJYX1ZK"
    )
    assert (
        normalize_source_url("https://shonenjumpplus.com/episode/14369603304938009871?foo=1")
        == "https://shonenjumpplus.com/episode/14369603304938009871"
    )


def test_infer_upcoming_month_day_rolls_year():
    now = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
    assert infer_upcoming_month_day("次回更新は12/28(月曜)予定です。", now) == date(2026, 12, 28)
    assert infer_upcoming_month_day("次回更新は12/10(木)予定です。", now) == date(2027, 12, 10)
    assert infer_upcoming_month_day("未定", now) is None


def test_parse_ongoing_text_stops_at_interesting_section():
    text = (
        "テスト作品A\t\t\t\t\t\t\thttps://yanmaga.jp/comics/test-work-a\n"
        "テスト作品B\t\t   \t\thttps://pocket.shonenmagazine.com/title/01001/episode/100001\n"
        "テスト作品C \t\t\t\t\t12.12\thttps://yanmaga.jp/comics/test-work-c\n"
        "\n"
        "Интересное\n"
        "https://example.com/should-not-be-imported\n"
    )
    candidates = parse_ongoing_text(text)
    assert [c.title_original for c in candidates] == ["テスト作品A", "テスト作品B", "テスト作品C"]
    assert candidates[1].source_url == "https://pocket.shonenmagazine.com/title/01001"
    assert candidates[1].platform == "pocket"
    assert candidates[2].date_hint == "12.12"
    assert "12.12" in (candidates[2].notes or "")
    assert len(candidates) == 3
