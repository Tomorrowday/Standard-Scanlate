from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from scanlate.tracker.models import Chapter, CheckRun, Series
from scanlate.tracker.schemas import ChapterCreate, SeriesCreate
from scanlate.tracker.services.monitoring import apply_check_result
from scanlate.tracker.services.tracker import create_chapter, create_series, next_release_info
from scanlate.tracker.sources import CheckResult, ReleaseInfo, SourceMetadata
from scanlate.tracker.sources.pocket import PocketAdapter

pytestmark = pytest.mark.unit


def make_series(db, with_chapter: bool = True) -> Series:
    with db.session() as session:
        series = create_series(
            session,
            SeriesCreate(
                title_original="Тестовый тайтл",
                source_url="https://yanmaga.jp/comics/test",
                platform="yanmaga",
            ),
        )
        if with_chapter:
            create_chapter(
                session,
                series.id,
                ChapterCreate(number=12, title="Своё название", label="Глава 12 — Своё название", translated=True),
            )
        session.flush()
        return series


def release(number, label, *, external_id=None, published=date(2026, 12, 10), kind="regular", access="free"):
    return ReleaseInfo(
        external_id=external_id or f"ext-{number}-{kind}",
        number=number,
        label=label,
        title=None,
        url=f"https://yanmaga.jp/comics/test/{external_id or number}-{kind}",
        published_at=published,
        access_status=access,
        kind=kind,
    )


def test_apply_check_links_manual_chapter_and_avoids_duplicates(db):
    series = make_series(db)
    result = CheckResult(
        releases=[
            release(12, "第１２話 公式名", external_id="abc12", published=date(2026, 12, 12)),
            release(13, "第１３話", external_id="abc13", published=date(2026, 12, 19)),
            release(None, "単行本宣伝話", external_id="promo", published=date(2026, 12, 1), kind="special"),
            release(None, "後日談", external_id="extra", published=date(2026, 12, 2), kind="special"),
        ],
        metadata=SourceMetadata(
            title_original="Не должно перезаписать",
            next_release_date=date(2026, 12, 26),
            next_release_announcement="Анонс: 第14話 — 26.12.2026",
            update_schedule="土曜更新",
            cover_url="https://example.com/cover.jpg",
        ),
    )
    with db.session() as session:
        series = session.scalar(select(Series).where(Series.id == series.id))
        total, added, run = apply_check_result(session, series, result)
        assert (total, added) == (4, 3)
        assert run.ok is True
        assert run.new_chapters == 3
        session.flush()

    with db.session() as session:
        series = session.scalar(select(Series).where(Series.id == series.id))
        chapters = list(session.scalars(select(Chapter).where(Chapter.series_id == series.id)).all())
        assert len(chapters) == 4

        manual = next(c for c in chapters if c.number == 12.0)
        assert manual.external_id == "abc12"
        # Ручная подпись и отметка перевода сохраняются.
        assert manual.label == "Глава 12 — Своё название"
        assert manual.translated is True
        assert manual.released_at == date(2026, 12, 12)

        thirteen = next(c for c in chapters if c.number == 13.0)
        assert thirteen.label == "第１３話"
        assert thirteen.released is True

        specials = [c for c in chapters if c.kind == "special"]
        assert {c.external_id for c in specials} == {"promo", "extra"}

        assert series.title_original == "Тестовый тайтл"
        assert series.next_release_announced_date == date(2026, 12, 26)
        assert "26.12.2026" in series.next_release_announcement
        assert series.next_release_announced_at is not None
        assert series.update_schedule == "土曜更新"
        assert series.last_check_status == "ok"
        assert series.last_checked_at is not None

        # Повторная проверка не создаёт дублей.
        total2, added2, _ = apply_check_result(session, series, result)
        assert (total2, added2) == (4, 0)
        assert session.query(Chapter).filter(Chapter.series_id == series.id).count() == 4
        assert session.query(CheckRun).filter(CheckRun.series_id == series.id).count() == 2


def test_apply_check_splits_pocket_parts_and_restores_special_numbers(db):
    with db.session() as session:
        series = create_series(
            session,
            SeriesCreate(
                title_original="Magazine Pocket",
                source_url="https://pocket.shonenmagazine.com/title/03396",
                platform="pocket",
            ),
        )
        first = create_chapter(session, series.id, ChapterCreate(number=1, label="【#1】"))
        first.external_id = "ep-1"
        part = create_chapter(session, series.id, ChapterCreate(number=2, label="【#2-1】"))
        part.external_id = "ep-2-1"
        # Старая специальная глава с ошибочно проставленным номером.
        final = create_chapter(session, series.id, ChapterCreate(number=15, label="【最終話】"))
        final.external_id = "ep-final"
        final.number = 15.0
        final.kind = "special"
        session.flush()
        series_id = series.id

    result = CheckResult(
        releases=[
            release(1, "【#1】", external_id="ep-1"),
            release(2.01, "【#2-1】", external_id="ep-2-1"),
            release(2.02, "【#2-2】", external_id="ep-2-2"),
            release(None, "【最終話】", external_id="ep-final", kind="special"),
        ]
    )
    with db.session() as session:
        series = session.scalar(select(Series).where(Series.id == series_id))
        total, added, _ = apply_check_result(session, series, result)
        assert (total, added) == (4, 1)
        session.flush()

    with db.session() as session:
        chapters = {
            c.external_id: c
            for c in session.scalars(select(Chapter).where(Chapter.series_id == series_id)).all()
        }
        assert chapters["ep-2-1"].number == 2.01
        assert chapters["ep-2-2"].number == 2.02
        assert chapters["ep-final"].number is None


def test_apply_check_completes_series_on_final_chapter_and_drops_stale_announcement(db):
    series = make_series(db, with_chapter=False)
    result = CheckResult(
        releases=[
            release(14, "【14話】ヌルヌルしててがんばれない", external_id="ep-14", published=date(2026, 11, 30)),
            release(
                None,
                "【最終話】翼がいないとがんばれない",
                external_id="ep-final",
                published=date(2026, 12, 14),
                kind="special",
            ),
        ],
        metadata=SourceMetadata(
            next_release_date=date(2026, 12, 28),
            next_release_announcement="次回更新は12/28(月曜)予定です。",
            update_schedule="隔週月曜",
        ),
    )
    with db.session() as session:
        stored = session.scalar(select(Series).where(Series.id == series.id))
        apply_check_result(session, stored, result)
        session.flush()

    with db.session() as session:
        stored = session.scalar(select(Series).where(Series.id == series.id))
        assert stored.status == "completed"
        assert stored.next_release_announced_date is None
        assert stored.next_release_announcement is None
        assert next_release_info(stored) is None


def test_pocket_collect_items_ignores_episodes_from_another_title():
    class FakeResponse:
        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

    responses = [
        FakeResponse(
            {
                "episode_list": [
                    {"episode_id": 435007, "title_id": 3202, "index": 1, "episode_name": "【1話】"},
                    # Эпизод 21-й главы другого тайтла, который Pocket иногда
                    # подмешивает в ответ /episode/list.
                    {"episode_id": 447995, "title_id": 3294, "index": 22, "episode_name": "【第21話】すれ違いの話"},
                ]
            }
        )
    ]
    items = PocketAdapter._collect_items(responses, "03202")
    assert [item["episode_id"] for item in items] == [435007]
