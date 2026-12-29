from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from scanlate.tracker.models import Chapter, Series, utcnow
from scanlate.tracker.parsing import jst_today
from scanlate.tracker.schemas import SeriesCreate
from scanlate.tracker.services.jobs import list_due_series
from scanlate.tracker.services.monitoring import apply_check_result
from scanlate.tracker.services.tracker import create_series
from scanlate.tracker.sources import CheckResult, ReleaseInfo, SourceMetadata

pytestmark = pytest.mark.unit


def _series(db, **kwargs) -> int:
    with db.session() as session:
        series = create_series(
            session,
            SeriesCreate(
                title_original="Auto Download Test",
                source_url="https://yanmaga.jp/comics/auto-download-test",
                platform="yanmaga",
                **kwargs,
            ),
        )
        session.flush()
        return int(series.id)


def _release(number: int, *, access: str = "free") -> ReleaseInfo:
    return ReleaseInfo(
        external_id=f"ext-{number}",
        number=number,
        label=f"Chapter {number}",
        title=None,
        url=f"https://yanmaga.jp/comics/auto-download-test/{number}",
        published_at=date(2026, 12, 29),
        access_status=access,
    )


def test_auto_download_candidates_only_new_free_chapters(db):
    sid = _series(db, auto_download_new=True)
    result = CheckResult(
        releases=[_release(1, access="free"), _release(2, access="locked")],
        metadata=SourceMetadata(),
    )
    with db.session() as session:
        series = session.scalar(select(Series).where(Series.id == sid))
        _, added, _ = apply_check_result(session, series, result)
        assert added == 2
        candidate_ids = list(getattr(series, "_auto_download_candidates", []))
        candidate_labels = {
            c.label
            for c in session.scalars(select(Chapter).where(Chapter.id.in_(candidate_ids))).all()
        }
        assert candidate_labels == {"Chapter 1"}


def test_auto_download_disabled_has_no_candidates(db):
    sid = _series(db, auto_download_new=False)
    result = CheckResult(releases=[_release(1, access="free")], metadata=SourceMetadata())
    with db.session() as session:
        series = session.scalar(select(Series).where(Series.id == sid))
        apply_check_result(session, series, result)
        assert list(getattr(series, "_auto_download_candidates", [])) == []


def test_scan_modes_and_release_poll_due(db, config):
    sid = _series(db)
    settings = {
        "check_interval_minutes": 60,
        "scan_mode": "on_start",
        "release_poll_interval_minutes": 15,
    }
    with db.session() as session:
        series = session.scalar(select(Series).where(Series.id == sid))
        now = utcnow()
        # after startup check — not due again in on_start mode
        startup = now - timedelta(minutes=1)
        series.last_checked_at = now
        session.flush()
        assert list_due_series(session, config, settings, startup_at=startup) == []
        # before startup — due
        assert list_due_series(session, config, settings, startup_at=now + timedelta(minutes=1)) == [sid]

        # daily / weekly respect 24h / 7d
        settings["scan_mode"] = "daily"
        assert list_due_series(session, config, settings) == []
        series.last_checked_at = now - timedelta(hours=25)
        session.flush()
        assert list_due_series(session, config, settings) == [sid]

        settings["scan_mode"] = "weekly"
        series.last_checked_at = now - timedelta(days=6)
        session.flush()
        assert list_due_series(session, config, settings) == []
        series.last_checked_at = now - timedelta(days=8)
        session.flush()
        assert list_due_series(session, config, settings) == [sid]

        # release day: poll every 15 min even if weekly interval not elapsed
        series.next_release_announced_date = jst_today()
        series.last_checked_at = now - timedelta(minutes=20)
        session.flush()
        assert list_due_series(session, config, settings) == [sid]
        assert series.release_poll_date is not None
        series.last_checked_at = now
        session.flush()
        assert list_due_series(session, config, settings) == []
