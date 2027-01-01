from __future__ import annotations

import re
from datetime import date
from typing import Any

from ..parsing import (
    clean_space,
    jst_today,
    parse_chapter_number,
    parse_iso_datetime,
    parse_iso_to_jst_date,
    parse_slash_date,
)
from ..models import utcnow
from .base import (
    AdapterContext,
    CheckResult,
    ReleaseInfo,
    SourceError,
    SourceMetadata,
    resolve_release_numbers,
)
from .http import make_client

WORK_API = "https://comic-walker.com/api/contents/details/work"


_SPECIAL_LABEL_RE = re.compile(
    r"(宣伝|おまけ|オマケ|番外|特別|後日談|エクストラ|extra|special|спец|твиттер|twitter)",
    re.I,
)


def episode_number(episode: dict[str, Any], label: str) -> float | None:
    """Реальный номер главы из японской подписи.

    ``internal.episodeNo`` на ComicWalker — сквозной порядковый номер записи
    (для серий с частями вида «第27話-2» он расходится с настоящим номером),
    поэтому он используется только как запасной вариант. Спецвыпуски и
    экстры без номера в подписи не должны получать порядковый номер главы.
    """
    parsed_label = parse_chapter_number(label)
    if parsed_label is not None:
        return parsed_label
    if episode.get("type") not in (None, "normal"):
        return None
    if label and _SPECIAL_LABEL_RE.search(label):
        return None
    internal = episode.get("internal") or {}
    raw = internal.get("episodeNo")
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw)
        except ValueError:
            pass
    return None


class ComicWalkerAdapter:
    """KadoComi / ComicWalker: JSON с первыми и последними главами отдаётся без браузера."""

    def check(self, source_url: str, context: AdapterContext) -> CheckResult:
        match = re.search(r"/detail/([^/?#]+)", source_url)
        if not match:
            raise SourceError("Не удалось определить код тайтла ComicWalker из ссылки")
        work_code = match.group(1)

        with make_client(referer="https://comic-walker.com/") as client:
            response = client.get(WORK_API, params={"workCode": work_code})
        if response.status_code != 200:
            raise SourceError(f"ComicWalker API вернул HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SourceError("ComicWalker API вернул не JSON") from exc

        work = payload.get("work")
        if not isinstance(work, dict):
            raise SourceError("ComicWalker API не вернул данные тайтла")

        today = jst_today()
        now = utcnow()
        raw_episodes: list[dict[str, Any]] = []
        for key in ("firstEpisodes", "latestEpisodes"):
            container = payload.get(key) or {}
            for episode in container.get("result") or []:
                if isinstance(episode, dict):
                    raw_episodes.append(episode)

        seen: set[str] = set()
        releases: list[ReleaseInfo] = []
        future_dates: list[date] = []
        for episode in raw_episodes:
            episode_code = episode.get("code")
            episode_uid = episode.get("id") or episode_code
            if not episode_uid or str(episode_uid) in seen:
                continue
            seen.add(str(episode_uid))

            update_dt = parse_iso_datetime(episode.get("updateDate"))
            if update_dt is not None and update_dt > now:
                future_date = parse_iso_to_jst_date(episode.get("updateDate"))
                if future_date:
                    future_dates.append(future_date)
                continue

            label = clean_space(" ".join(part for part in [episode.get("title"), episode.get("subTitle")] if part))
            if not label:
                label = "Спецвыпуск"
            number = episode_number(episode, label)
            kind = "regular" if (episode.get("type") in (None, "normal") and number is not None) else "special"

            delivery = parse_iso_datetime(episode.get("deliveryPeriod"))
            is_active = episode.get("isActive", True)
            if not is_active:
                access = "locked"
            elif delivery is not None and delivery <= now:
                access = "expired"
            else:
                access = "free"

            reader_code = episode_code or episode_uid
            releases.append(
                ReleaseInfo(
                    # viewer API принимает UUID эпизода, а не читаемый код.
                    external_id=str(episode_uid),
                    number=number,
                    label=label,
                    title=clean_space(episode.get("subTitle")) or None,
                    url=f"https://comic-walker.com/detail/{work_code}/episodes/{reader_code}",
                    published_at=parse_iso_to_jst_date(episode.get("updateDate")) or today,
                    access_status=access,
                    kind=kind,
                )
            )

        if not releases:
            raise SourceError("ComicWalker не вернул ни одной вышедшей главы")
        resolve_release_numbers(releases)

        try:
            numeric_code = int(work_code.split("_")[1]) if "_" in work_code else None
        except (ValueError, IndexError):
            numeric_code = None

        meta = SourceMetadata(
            title_original=clean_space(work.get("title")) or None,
            cover_url=work.get("originalThumbnail") or work.get("thumbnail"),
            description=clean_space(work.get("summary"))[:2000] or None,
        )
        next_text = clean_space(work.get("nextUpdateDateText"))
        next_date = parse_slash_date(next_text)
        if next_date and next_date >= today:
            meta.next_release_date = next_date
            meta.next_release_announcement = f"次回更新予定日: {next_text}"
        elif future_dates:
            meta.next_release_date = min(future_dates)
            meta.next_release_announcement = f"Анонс: {meta.next_release_date.strftime('%d.%m.%Y')}"

        # numeric_code оставлен для отладки случаев, когда workCode нестандартный.
        _ = numeric_code
        return CheckResult(releases=releases, metadata=meta)
