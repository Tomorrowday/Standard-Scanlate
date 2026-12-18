"""Проверка целостности библиотеки и связей трекер ↔ переводчик.

Ищет:
* потерянные страницы (записи БД без файлов, битые пути clean/translated);
* битые ссылки (series_links/chapter_links, записи переводчика без
  канонических сущностей, sidecar с чужим UID);
* две разные версии одной страницы (дубли page_number, несколько форматов
  одной страницы в папке этапа, legacy-копия в translation/ отличается от
  канонического источника).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import (
    _norm_key,
    chapter_dir_existing,
    find_garbage,
    read_json,
    scan_library,
)
from .paths import (
    CANONICAL_SOURCE_STAGES,
    chapter_clean_dir,
    chapter_source_pages,
    chapter_translated_dir,
    list_images,
)


def _issue(
    issues: list[dict[str, Any]],
    kind: str,
    message: str,
    *,
    severity: str = "error",
    **extra: Any,
) -> None:
    issues.append({"type": kind, "severity": severity, "message": message, **extra})


def _file_hash(path: Path) -> str | None:
    import hashlib

    try:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def check_integrity(session: Session, root: str | Path) -> dict[str, Any]:
    root_path = Path(root).expanduser().resolve(strict=False)
    issues: list[dict[str, Any]] = []
    from scanlate.tracker.models import Chapter, ChapterLink, Series, SeriesLink

    # Импорт legacy-моделей переводчика (таблицы в единой БД).
    try:
        from scanlate.translator.models import Page as TranslatorPage
        from scanlate.translator.models import TranslatorChapter, TranslatorTitle
    except Exception:  # pragma: no cover
        TranslatorPage = TranslatorChapter = TranslatorTitle = None  # type: ignore

    series_map = {s.id: s for s in session.scalars(select(Series)).all()}
    chapter_map = {c.id: c for c in session.scalars(select(Chapter)).all()}
    index = scan_library(root_path)

    # --- 1. Ссылки series_links / chapter_links --------------------------------
    title_ids: set[int] = set()
    translator_chapters: dict[int, Any] = {}
    if TranslatorTitle is not None:
        for title in session.scalars(select(TranslatorTitle)).all():
            title_ids.add(int(title.id))
            if title.canonical_series_id is None or int(title.canonical_series_id) not in series_map:
                _issue(
                    issues,
                    "broken_link",
                    f"translator_titles #{title.id}: нет канонической серии",
                    table="translator_titles",
                    id=title.id,
                )
    if TranslatorChapter is not None:
        for tch in session.scalars(select(TranslatorChapter)).all():
            translator_chapters[int(tch.id)] = tch
            if tch.canonical_chapter_id is None or int(tch.canonical_chapter_id) not in chapter_map:
                _issue(
                    issues,
                    "broken_link",
                    f"translator_chapters #{tch.id}: нет канонической главы",
                    table="translator_chapters",
                    id=tch.id,
                )
            if int(tch.title_id) not in title_ids:
                _issue(
                    issues,
                    "broken_link",
                    f"translator_chapters #{tch.id}: нет translator_titles #{tch.title_id}",
                    table="translator_chapters",
                    id=tch.id,
                )

    for link in session.scalars(select(SeriesLink)).all():
        if link.tracker_series_id not in series_map:
            _issue(issues, "broken_link", f"series_links: серия #{link.tracker_series_id} не найдена", table="series_links")
        if int(link.translator_title_id) not in title_ids:
            _issue(issues, "broken_link", f"series_links: тайтл переводчика #{link.translator_title_id} не найден", table="series_links")

    links_by_chapter: dict[int, ChapterLink] = {}
    for link in session.scalars(select(ChapterLink)).all():
        links_by_chapter[int(link.tracker_chapter_id)] = link
        if link.tracker_chapter_id not in chapter_map:
            _issue(issues, "broken_link", f"chapter_links: глава #{link.tracker_chapter_id} не найдена", table="chapter_links")
        if int(link.translator_chapter_id) not in translator_chapters:
            _issue(issues, "broken_link", f"chapter_links: глава переводчика #{link.translator_chapter_id} не найдена", table="chapter_links")

    # У каждой главы переводчика должна быть связь chapter_links.
    linked_translator_ids = {int(link.translator_chapter_id) for link in links_by_chapter.values()}
    for tch_id in translator_chapters:
        if tch_id not in linked_translator_ids:
            _issue(
                issues,
                "broken_link",
                f"translator_chapters #{tch_id}: нет записи chapter_links",
                table="translator_chapters",
                id=tch_id,
            )

    # --- 2. Страницы переводчика: файлы и дубли --------------------------------
    if TranslatorPage is not None:
        pages = list(session.scalars(select(TranslatorPage).order_by(TranslatorPage.chapter_id, TranslatorPage.page_number)).all())
        by_chapter: dict[int, list[Any]] = {}
        for page in pages:
            by_chapter.setdefault(int(page.chapter_id), []).append(page)
            if page.file_path and not Path(page.file_path).is_file():
                _issue(
                    issues,
                    "lost_page",
                    f"страница #{page.id}: файл-источник не найден: {page.file_path}",
                    page_id=page.id,
                    chapter_id=page.chapter_id,
                    path=page.file_path,
                )
            if page.clean_path and not Path(page.clean_path).is_file():
                _issue(
                    issues,
                    "lost_page",
                    f"страница #{page.id}: файл clean не найден: {page.clean_path}",
                    page_id=page.id,
                    chapter_id=page.chapter_id,
                    path=page.clean_path,
                )
        for chapter_id, items in by_chapter.items():
            numbers: dict[int, list[int]] = {}
            for page in items:
                numbers.setdefault(int(page.page_number), []).append(int(page.id))
            for number, ids in numbers.items():
                if len(ids) > 1:
                    _issue(
                        issues,
                        "duplicate_page",
                        f"глава переводчика #{chapter_id}: несколько записей страницы №{number}: {ids}",
                        chapter_id=chapter_id,
                        page_number=number,
                    )
            # Для страниц со статусом done должен существовать запечённый файл.
            for page in items:
                if str(page.status or "") == "done" and page.file_path:
                    from .paths import page_translated_path

                    translated = page_translated_path(page.file_path)
                    if not translated.is_file():
                        candidates = list_images(chapter_translated_dir(Path(page.file_path).parent)) if (Path(page.file_path).parent / "translated").is_dir() else []
                        stem_match = any(p.stem.casefold() == Path(page.file_path).stem.casefold() for p in candidates)
                        if not stem_match:
                            _issue(
                                issues,
                                "lost_page",
                                f"страница #{page.id}: статус done, но файл translated не найден",
                                page_id=page.id,
                                chapter_id=chapter_id,
                                path=str(translated),
                                severity="warning",
                            )

    # --- 3. Папки глав: единые имена, конфликты версий, sidecar ----------------
    for series_dir, chapter_dir in index.chapter_dirs:
        sidecar = read_json(chapter_dir / "chapter.json")
        sidecar_dict = sidecar if isinstance(sidecar, dict) else {}
        # Несколько файлов с одинаковым stem в одной папке этапа — две версии страницы.
        stage_dirs: list[tuple[str, Path]] = [
            (stage, chapter_dir / stage) for stage in CANONICAL_SOURCE_STAGES
        ]
        stage_dirs.extend(
            [
                ("clean", chapter_clean_dir(chapter_dir)),
                ("translated", chapter_translated_dir(chapter_dir)),
            ]
        )
        for stage, folder in stage_dirs:
            if folder.is_dir():
                files = list_images(folder)
                stems: dict[str, list[str]] = {}
                for file in files:
                    stems.setdefault(file.stem.casefold(), []).append(file.name)
                for stem, names in stems.items():
                    if len(names) > 1:
                        _issue(
                            issues,
                            "duplicate_version",
                            f"{chapter_dir.name}: несколько форматов одной страницы '{stem}' в {stage}: {names}",
                            path=str(folder),
                            severity="warning",
                        )
        # Legacy-копия в translation/ не должна отличаться от канонического источника.
        if (chapter_dir / "translation").is_dir() and any(
            (chapter_dir / stage).is_dir() and list_images(chapter_dir / stage)
            for stage in CANONICAL_SOURCE_STAGES
        ):
            canonical_files: dict[str, list[Path]] = {}
            for stage in CANONICAL_SOURCE_STAGES:
                for file in list_images(chapter_dir / stage):
                    canonical_files.setdefault(file.name, []).append(file)
            for legacy in list_images(chapter_dir / "translation"):
                matches = canonical_files.get(legacy.name) or []
                if matches:
                    legacy_hash = _file_hash(legacy)
                    if not any(_file_hash(candidate) == legacy_hash for candidate in matches):
                        _issue(
                            issues,
                            "duplicate_version",
                            f"{chapter_dir.name}: копия {legacy.name} в translation/ отличается от канонического файла",
                            path=str(legacy),
                            severity="warning",
                        )
                else:
                    _issue(
                        issues,
                        "duplicate_version",
                        f"{chapter_dir.name}: лишняя копия {legacy.name} в корне translation/",
                        path=str(legacy),
                        severity="warning",
                    )

    # Sidecar UID/ссылки и главы без файлов.
    sidecars_by_uid: dict[str, list[Path]] = {}
    for _sdir, cdir in index.chapter_dirs:
        sidecar = read_json(cdir / "chapter.json")
        if isinstance(sidecar, dict) and sidecar.get("uid"):
            sidecars_by_uid.setdefault(str(sidecar["uid"]), []).append(cdir)
    for uid, dirs in sidecars_by_uid.items():
        if len(dirs) > 1:
            _issue(issues, "duplicate_chapter_dir", f"UID {uid} встречается в нескольких папках: {[str(p) for p in dirs]}")

    for chapter in chapter_map.values():
        if chapter.raw_path:
            if not Path(chapter.raw_path).exists():
                _issue(
                    issues,
                    "lost_page",
                    f"глава #{chapter.id}: raw_path не существует: {chapter.raw_path}",
                    chapter_id=chapter.id,
                    path=chapter.raw_path,
                )
        if chapter.uid:
            cdir = chapter_dir_existing(root_path, chapter, index, session=session)
            if cdir is not None:
                sidecar = read_json(cdir / "chapter.json")
                if isinstance(sidecar, dict):
                    sidecar_uid = sidecar.get("uid")
                    if sidecar_uid and sidecar_uid != chapter.uid:
                        _issue(
                            issues,
                            "broken_link",
                            f"глава #{chapter.id}: UID sidecar не совпадает ({sidecar_uid} != {chapter.uid})",
                            chapter_id=chapter.id,
                            path=str(cdir / "chapter.json"),
                        )
                    sidecar_tracker = sidecar.get("tracker_chapter_id")
                    if sidecar_tracker is not None and int(sidecar_tracker) != chapter.id:
                        _issue(
                            issues,
                            "broken_link",
                            f"глава #{chapter.id}: sidecar указывает на главу #{sidecar_tracker}",
                            chapter_id=chapter.id,
                            path=str(cdir / "chapter.json"),
                        )
                source_stage, _dir, files = chapter_source_pages(cdir)
                link = links_by_chapter.get(chapter.id)
                if files and link is None and chapter.downloaded and chapter.translated:
                    _issue(
                        issues,
                        "missing_link",
                        f"глава #{chapter.id}: файлы есть, но нет связи с переводчиком",
                        chapter_id=chapter.id,
                        path=str(cdir),
                        severity="warning",
                    )

    by_type: dict[str, int] = {}
    for issue in issues:
        by_type[issue["type"]] = by_type.get(issue["type"], 0) + 1
    return {
        "ok": not any(i["severity"] == "error" for i in issues),
        "issues_count": len(issues),
        "errors_count": sum(1 for i in issues if i["severity"] == "error"),
        "warnings_count": sum(1 for i in issues if i["severity"] == "warning"),
        "by_type": by_type,
        "issues": issues,
    }


__all__ = ["check_integrity"]
