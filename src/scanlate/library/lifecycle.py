"""Жизненный цикл главы: проверка скачанного, связь с переводом, пересчёт статусов.

Здесь собраны операции, которые раньше выполнялись вручную или были размазаны
по обработчикам:
* ``validate_image_files`` — проверка файлов после скачивания/копирования;
* ``mark_chapter_downloaded`` — выставление «Скачено» только после проверки;
* ``connect_chapter_to_translation`` — явное подключение главы к переводу
  (после апскейла / без апскейла / автоматически) без второго дубля связи;
* ``reconcile_chapter_statuses`` — пересчёт статусов и связей для всех глав.
"""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import paths as structure
from .core import (
    chapter_dir_existing,
    ensure_chapter_dir,
    ensure_uid,
    read_json,
    refresh_chapter_sidecar,
    scan_library,
    set_stage_state,
    set_sidecar_operation,
)
from .links import ensure_translation_for_chapter
from .operations import consolidate_source_dirs
from .volumes import refresh_volume_sidecar_file
from scanlate.tracker.models import Chapter, ChapterLink, Series, SeriesLink, Volume

IMAGE_EXTENSIONS = structure.IMAGE_EXTENSIONS


def validate_image_files(paths: Iterable[str | Path]) -> dict[str, Any]:
    """Проверяет, что файлы существуют, непустые и читаются как изображения."""
    checked = 0
    missing: list[str] = []
    invalid: list[str] = []
    total_bytes = 0
    for value in paths:
        path = Path(value)
        checked += 1
        if not path.is_file():
            missing.append(str(path))
            continue
        try:
            size = path.stat().st_size
        except OSError:
            missing.append(str(path))
            continue
        if size <= 0:
            invalid.append(str(path))
            continue
        try:
            with path.open("rb") as fh:
                head = fh.read(16)
        except OSError:
            invalid.append(str(path))
            continue
        ext = path.suffix.lower()
        signatures = {
            ".jpg": (b"\xff\xd8\xff",),
            ".jpeg": (b"\xff\xd8\xff",),
            ".png": (b"\x89PNG\r\n\x1a\n",),
            ".gif": (b"GIF87a", b"GIF89a"),
            ".bmp": (b"BM",),
            ".webp": (b"RIFF",),
            ".tif": (b"II*\x00", b"MM\x00*"),
            ".tiff": (b"II*\x00", b"MM\x00*"),
            ".avif": (b"\x00\x00\x00",),
        }
        valid = any(head.startswith(sig) for sig in signatures.get(ext, ())) if ext in signatures else False
        if not valid:
            # Нестандартное расширение/формат: пробуем декодировать заголовок Pillow.
            try:
                with Image.open(path) as image:
                    image.verify()
                valid = True
            except Exception:
                valid = False
        if not valid:
            invalid.append(str(path))
            continue
        total_bytes += size
    return {
        "ok": bool(checked > 0 and not missing and not invalid),
        "checked": checked,
        "missing": missing,
        "invalid": invalid,
        "total_bytes": total_bytes,
    }


def list_source_files_for_download(directory: str | Path) -> list[Path]:
    return structure.list_images(directory)


def mark_chapter_downloaded(
    session: Session,
    chapter: Chapter,
    raw_dir: str | Path,
    *,
    pages: int | None = None,
    source: str = "downloader",
    source_stage: str = "raw",
    source_fingerprint: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Фиксирует успешное скачивание/копирование исходников после проверки файлов.

    ``source_stage`` — канонический этап-источник (raw/retouch/upscale): при
    разбиении апскейленного тома глава может не иметь папки raw, и её
    исходником становится upscale.
    """
    raw_path = Path(raw_dir)
    files = list_source_files_for_download(raw_path)
    verification = validate_image_files(files)
    if not verification["ok"]:
        raise ValueError(
            "Проверка исходных страниц не пройдена: "
            + ", ".join((verification["missing"] + verification["invalid"])[:3] or ["нет файлов"])
        )
    stage = source_stage if source_stage in ("raw", "retouch", "upscale") else "raw"
    today = date.today()
    chapter.raw_status = "ready"
    chapter.raw_path = str(raw_path)
    chapter.raw_pages = pages if pages is not None else len(files)
    chapter.raw_downloaded_at = datetime.now(timezone.utc)
    chapter.raw_source = source
    chapter.raw_error = None
    chapter.downloaded = True
    chapter.downloaded_at = chapter.downloaded_at or today
    if chapter.uid:
        set_stage_state(
            session,
            chapter.uid,
            stage,
            "ready",
            source_fingerprint=source_fingerprint,
            details=details or {"files": len(files), "source": source},
        )
    session.flush()
    return verification


def _rebase_chapter_path(value: str | None, old_dir: Path, new_dir: Path) -> str | None:
    if not value:
        return value
    try:
        old_resolved = old_dir.resolve(strict=False)
        target = Path(value).expanduser()
        if not target.is_absolute():
            return value
        resolved = target.resolve(strict=False)
        try:
            rel = resolved.relative_to(old_resolved)
        except ValueError:
            return value
        return str(new_dir / rel)
    except (OSError, ValueError):
        return value


def sync_chapter_folders_and_labels(
    session: Session,
    root: str | Path,
    series: Series,
    *,
    index: Any | None = None,
) -> int:
    """Сверяет имена папок глав и подписи в переводчике с номерами/лейблами.

    Нужно после смены нумерации источника (например, ComicWalker отдавал
    сквозные номера вместо реальных «第27話-2»): папка «Глава 034» становится
    «Глава 027.02», а translator_chapters.chapter_number получает актуальную
    подпись главы. Все пути в БД (raw_path, folder_path, pages) переносятся.
    """
    from scanlate.library.core import chapter_dir_existing, readable_chapter_name
    from scanlate.tracker.models import ChapterLink

    root_path = Path(root).expanduser().resolve(strict=False)
    if not series.chapters:
        return 0
    if index is None:
        index = scan_library(root_path)
    try:
        from scanlate.translator.models import Page as TranslatorPage
        from scanlate.translator.models import TranslatorChapter
    except Exception:
        TranslatorChapter = None  # type: ignore[assignment]
        TranslatorPage = None  # type: ignore[assignment]

    changed = 0
    suffix_re = re.compile(r"\s*\(\d+\)$")
    for chapter in list(series.chapters):
        tch = None
        if TranslatorChapter is not None:
            tch = session.scalar(
                select(TranslatorChapter).where(
                    TranslatorChapter.canonical_chapter_id == chapter.id
                )
            )
            if tch is None and chapter.uid:
                link = session.scalar(
                    select(ChapterLink).where(ChapterLink.tracker_chapter_id == chapter.id)
                )
                if link is not None:
                    tch = session.get(TranslatorChapter, link.translator_chapter_id)
            if tch is not None:
                desired_label = chapter.label or (
                    str(chapter.number) if chapter.number is not None else ""
                )
                if desired_label and tch.chapter_number != desired_label:
                    tch.chapter_number = desired_label
                    changed += 1
        cdir = chapter_dir_existing(root_path, chapter, index, session=session)
        if cdir is None or not cdir.is_dir():
            continue
        proposed = readable_chapter_name(chapter.number, chapter.kind, chapter.label)
        base_current = suffix_re.sub("", cdir.name)
        if base_current.casefold() == proposed.casefold():
            continue
        target_dir = cdir.parent / proposed
        if target_dir.exists() and target_dir.resolve() != cdir.resolve():
            continue
        old_dir = cdir
        try:
            os.rename(old_dir, target_dir)
        except OSError:
            continue
        chapter.raw_path = _rebase_chapter_path(chapter.raw_path, old_dir, target_dir)
        if tch is not None:
            tch.folder_path = _rebase_chapter_path(tch.folder_path, old_dir, target_dir)
            if TranslatorPage is not None:
                for page in session.scalars(
                    select(TranslatorPage).where(TranslatorPage.chapter_id == tch.id)
                ).all():
                    page.file_path = _rebase_chapter_path(page.file_path, old_dir, target_dir)
                    page.clean_path = _rebase_chapter_path(page.clean_path, old_dir, target_dir)
        if chapter.uid:
            index.chapters_by_uid[chapter.uid] = target_dir
            index.chapter_dirs = [
                (sdir, target_dir if cdir_item == old_dir else cdir_item)
                for sdir, cdir_item in index.chapter_dirs
            ]
        # Освобождаем блокировку БД до записи sidecar на диск.
        session.commit()
        refresh_chapter_sidecar(
            target_dir,
            root=root_path,
            session=session,
            chapter=chapter,
            series=series,
        )
        changed += 1
    if changed:
        session.flush()
    return changed


def sync_series_chapter_sources(session: Session, root: str | Path, series: Series) -> int:
    """Подтягивает статусы глав трекера из реальной библиотеки.

    Если папка главы осталась на диске после удаления из БД (или raw_path
    потерян), глава снова связывается с папкой и получает ``raw_status=ready``
    и ``downloaded=True``. Особенно важно для глав, пересозданных мониторингом:
    у них новый id/UID, но папка в библиотеке уже существует.
    """
    root_path = Path(root).expanduser().resolve(strict=False)
    index = scan_library(root_path)
    changed = 0
    for chapter in list(series.chapters):
        if chapter.raw_status == "ready" and chapter.raw_path and Path(chapter.raw_path).is_dir():
            if not chapter.downloaded:
                chapter.downloaded = True
                changed += 1
            continue
        cdir = chapter_dir_existing(root_path, chapter, index, session=session)
        if cdir is None:
            continue
        stage, source_dir, files = structure.chapter_source_pages(cdir)
        if not files:
            continue
        if not chapter.uid:
            ensure_uid(session, chapter)
        if stage in ("raw", "retouch", "upscale") and source_dir is not None:
            chapter.raw_status = "ready"
            chapter.raw_path = str(source_dir)
            chapter.raw_pages = len(files)
        elif stage == "translation":
            chapter.raw_status = "ready"
            chapter.raw_path = None
            chapter.raw_pages = len(files)
        else:
            continue
        chapter.downloaded = True
        if chapter.downloaded_at is None:
            chapter.downloaded_at = date.today()
        if chapter.uid and stage in ("raw", "retouch", "upscale"):
            set_stage_state(session, chapter.uid, stage, "ready")
        # Не держим блокировку записи SQLite, пока пишем sidecar на диск.
        session.commit()
        refresh_chapter_sidecar(
            cdir,
            root=root_path,
            session=session,
            chapter=chapter,
            series=series,
        )
        changed += 1
    if changed:
        session.flush()
        session.commit()
    # Имена папок и подписи в переводчике должны совпадать с актуальными
    # номерами/лейблами глав (в том числе после перенумерации источника).
    sync_chapter_folders_and_labels(session, root_path, series, index=index)
    return changed


def _remap_translator_pages(session: Session, path_map: dict[str, str]) -> int:
    """Обновляет pages.file_path по карте старых/новых путей исходников."""
    if not path_map:
        return 0
    try:
        from scanlate.translator.models import Page as TranslatorPage
    except Exception:  # pragma: no cover
        return 0
    from .core import _norm_key

    norm = {_norm_key(old): new for old, new in path_map.items()}
    changed = 0
    for page in session.scalars(select(TranslatorPage)).all():
        if not page.file_path:
            continue
        new_path = norm.get(_norm_key(page.file_path))
        if new_path and new_path != page.file_path:
            page.file_path = new_path
            changed += 1
    if changed:
        session.flush()
    return changed


def consolidate_all_source_dirs(
    session: Session, root: str | Path, *, apply: bool = True
) -> dict[str, Any]:
    """Однократно сворачивает старые папки retouch/upscale в raw у глав и томов."""
    root_path = Path(root).expanduser().resolve(strict=False)
    index = scan_library(root_path)
    changed_chapters = 0
    changed_volumes = 0
    remapped_pages = 0
    if not apply:
        for _sdir, cdir in index.chapter_dirs:
            if (cdir / "retouch").is_dir() or (cdir / "upscale").is_dir():
                changed_chapters += 1
        return {
            "apply": False,
            "chapters": changed_chapters,
            "volumes": 0,
            "pages_remapped": 0,
        }

    for sdir, cdir in index.chapter_dirs:
        side = read_json(cdir / "chapter.json")
        side = side if isinstance(side, dict) else {}
        had_legacy = (cdir / "retouch").is_dir() or (cdir / "upscale").is_dir()
        if not had_legacy:
            continue
        result = consolidate_source_dirs(cdir)
        if not result.get("changed"):
            continue
        changed_chapters += 1
        remapped_pages += _remap_translator_pages(session, result.get("path_map") or {})
        chapter = None
        if side.get("tracker_chapter_id") is not None:
            try:
                chapter = session.get(Chapter, int(side["tracker_chapter_id"]))
            except (TypeError, ValueError):
                chapter = None
        if chapter is not None:
            raw_files = structure.list_images(cdir / "raw")
            if raw_files:
                chapter.raw_path = str(cdir / "raw")
                chapter.raw_status = "ready"
                chapter.raw_pages = len(raw_files)
                chapter.downloaded = True
                if chapter.downloaded_at is None:
                    chapter.downloaded_at = date.today()
            for op_stage, applied in (result.get("operations") or {}).items():
                if applied and chapter.uid:
                    set_stage_state(session, chapter.uid, op_stage, "ready")
        for op_stage, applied in (result.get("operations") or {}).items():
            if applied:
                set_sidecar_operation(cdir, op_stage, True, root=root_path)
        series_row = session.get(Series, chapter.series_id) if chapter is not None else None
        # Коммитим изменения по главе и только потом пишем sidecar/переходим
        # к следующей главе, чтобы не держать блокировку SQLite долго.
        session.commit()
        refresh_chapter_sidecar(
            cdir,
            root=root_path,
            session=session,
            chapter=chapter,
            series=series_row,
        )

    # Тома серий.
    series_root = root_path / "series"
    if series_root.is_dir():
        for sdir in sorted(p for p in series_root.iterdir() if p.is_dir()):
            vroot = sdir / "volumes"
            if not vroot.is_dir():
                continue
            for vdir in sorted(p for p in vroot.iterdir() if p.is_dir()):
                if not ((vdir / "retouch").is_dir() or (vdir / "upscale").is_dir()):
                    continue
                result = consolidate_source_dirs(vdir)
                if not result.get("changed"):
                    continue
                changed_volumes += 1
                side = read_json(vdir / "volume.json")
                side = side if isinstance(side, dict) else {}
                volume = None
                if side.get("tracker_volume_id") is not None:
                    try:
                        volume = session.get(Volume, int(side["tracker_volume_id"]))
                    except (TypeError, ValueError):
                        volume = None
                uid = (volume.uid if volume is not None else None) or side.get("uid")
                for op_stage, applied in (result.get("operations") or {}).items():
                    if applied:
                        set_sidecar_operation(vdir, op_stage, True, root=root_path)
                        if uid:
                            set_stage_state(session, uid, op_stage, "ready")
                session.commit()
                refresh_volume_sidecar_file(vdir, root_path)
    session.flush()
    return {
        "apply": True,
        "chapters": changed_chapters,
        "volumes": changed_volumes,
        "pages_remapped": remapped_pages,
    }


def connect_chapter_to_translation(
    session: Session,
    root: str | Path,
    chapter_id: int,
    *,
    mode: str = "auto",
    chapter_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Явное подключение главы к переводу.

    ``mode``:
      * ``after_upscale`` — использовать апскейл (ошибка, если апскейла нет);
      * ``without_upscale`` — подключить без апскейла (raw/retouch/legacy);
      * ``auto`` — лучший доступный источник (retouch > upscale > raw).
    Повторный вызов не создаёт вторую связь.
    """
    from scanlate.library.paths import has_images

    root_path = Path(root).expanduser().resolve(strict=False)
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise LookupError("Глава не найдена")
    series = session.get(Series, chapter.series_id)
    if series is None:
        raise LookupError("Тайтл главы не найден")
    if chapter_dir is not None:
        from .core import ensure_within_root

        candidate = Path(chapter_dir).expanduser()
        if not candidate.is_absolute():
            candidate = root_path / candidate
        try:
            candidate = ensure_within_root(candidate.resolve(strict=False), root_path)
        except Exception:  # noqa: BLE001
            candidate = None
        cdir = candidate if candidate is not None and candidate.is_dir() else None
    else:
        index = scan_library(root_path)
        cdir = chapter_dir_existing(root_path, chapter, index, session=session)
    if mode == "after_upscale":
        if cdir is None or not has_images(cdir / "raw"):
            raise ValueError("У главы нет исходных страниц raw для перевода.")
        source_stage = "raw"
    elif mode == "without_upscale":
        if cdir is not None and has_images(cdir / "raw"):
            source_stage = "raw"
        elif cdir is not None and structure.legacy_translation_root_pages(cdir):
            source_stage = "translation"
        else:
            raise ValueError(
                "У главы нет исходников для перевода (нужны страницы в raw или translation)."
            )
    elif mode == "auto":
        source_stage = None
    else:
        raise ValueError(f"Неизвестный режим подключения к переводу: {mode}")
    if cdir is None:
        cdir = ensure_chapter_dir(session, root_path, chapter, series=series, create=True)
    # Если связь уже есть — возвращаем её без дубля.
    result = ensure_translation_for_chapter(
        session,
        root_path,
        chapter_id,
        source_stage=source_stage,
        source_chapter_dir=cdir,
    )
    refresh_chapter_sidecar(
        cdir, root=root_path, session=session, chapter=chapter, series=series
    )
    result["mode"] = mode
    return result


def _natural_chapter_dir_map(index) -> dict[str, Path]:
    return {str(uid): path for uid, path in index.chapters_by_uid.items() if uid}


def _compute_translated(session: Session, tch_id: int) -> tuple[bool, bool]:
    """(translated_ready, has_progress) по страницам и текстам главы переводчика."""
    try:
        from scanlate.translator.models import Page as TranslatorPage, TextBlock
    except Exception:  # pragma: no cover
        return False, False
    pages = list(session.scalars(select(TranslatorPage).where(TranslatorPage.chapter_id == tch_id)).all())
    if not pages:
        return False, False
    all_translated = True
    any_progress = False
    for page in pages:
        if str(page.status or "") == "done":
            any_progress = True
            continue
        blocks = list(session.scalars(select(TextBlock).where(TextBlock.page_id == page.id)).all())
        has_rus = any(bool((b.rus_text or "").strip()) for b in blocks)
        if has_rus:
            any_progress = True
        else:
            all_translated = False
    return bool(all_translated and any_progress), any_progress


def reconcile_chapter_statuses(
    session: Session,
    root: str | Path,
    *,
    apply: bool = True,
) -> dict[str, Any]:
    """Назначает корректные связи и пересчитывает статусы всех существующих глав.

    Без ``apply`` возвращает только план изменений.
    """
    root_path = Path(root).expanduser().resolve(strict=False)
    index = scan_library(root_path)
    by_uid = _natural_chapter_dir_map(index)
    by_tracker_id: dict[int, Path] = {}
    for _sdir, cdir in index.chapter_dirs:
        side = read_json(cdir / "chapter.json")
        if isinstance(side, dict) and side.get("tracker_chapter_id") is not None:
            try:
                by_tracker_id[int(side["tracker_chapter_id"])] = cdir
            except (TypeError, ValueError):
                pass

    try:
        from scanlate.translator.models import Page as TranslatorPage
        from scanlate.translator.models import TranslatorChapter, TranslatorTitle
    except Exception:  # pragma: no cover
        TranslatorChapter = TranslatorTitle = TranslatorPage = None  # type: ignore

    titles = list(session.scalars(select(TranslatorTitle)).all()) if TranslatorTitle else []
    title_by_canonical = {int(t.canonical_series_id): t for t in titles if t.canonical_series_id is not None}
    tchs = list(session.scalars(select(TranslatorChapter)).all()) if TranslatorChapter else []
    tch_by_canonical = {int(t.canonical_chapter_id): t for t in tchs if t.canonical_chapter_id is not None}
    tch_by_id = {int(t.id): t for t in tchs}

    series_list = list(session.scalars(select(Series).order_by(Series.id)).all())
    chapters = list(session.scalars(select(Chapter).order_by(Chapter.id)).all())
    existing_links = {
        int(link.tracker_chapter_id): link for link in session.scalars(select(ChapterLink)).all()
    }
    existing_series_links = {
        int(link.tracker_series_id): link for link in session.scalars(select(SeriesLink)).all()
    }
    today = date.today()
    updates: list[dict[str, Any]] = []
    link_actions: list[dict[str, Any]] = []

    # --- series: uid и series_links -------------------------------------------
    series_uids: dict[int, str] = {}
    for series in series_list:
        if not series.uid:
            if apply:
                import uuid

                series.uid = str(uuid.uuid4())
                session.flush()
            link_actions.append({"type": "assign_series_uid", "series_id": series.id})
        series_uids[series.id] = series.uid or ""
        title = title_by_canonical.get(series.id)
        if title is not None and series.uid:
            link = existing_series_links.get(series.id)
            if link is None:
                link_actions.append(
                    {
                        "type": "create_series_link",
                        "series_id": series.id,
                        "series_uid": series.uid,
                        "translator_title_id": int(title.id),
                    }
                )
                if apply:
                    link = SeriesLink(
                        series_uid=series.uid,
                        tracker_series_id=series.id,
                        translator_title_id=int(title.id),
                    )
                    session.add(link)
                    existing_series_links[series.id] = link
            elif link.series_uid != series.uid or int(link.translator_title_id) != int(title.id):
                link_actions.append(
                    {
                        "type": "update_series_link",
                        "series_id": series.id,
                        "series_uid": series.uid,
                        "translator_title_id": int(title.id),
                    }
                )
                if apply:
                    link.series_uid = series.uid
                    link.translator_title_id = int(title.id)

    # --- chapters -------------------------------------------------------------
    for chapter in chapters:
        actions_for_chapter: list[dict[str, Any]] = []
        if not chapter.uid:
            actions_for_chapter.append({"type": "assign_chapter_uid"})
            if apply:
                ensure_uid(session, chapter)
        cdir = by_uid.get(chapter.uid or "") or by_tracker_id.get(chapter.id)
        if cdir is None:
            from .core import chapter_dir_existing

            cdir = chapter_dir_existing(root_path, chapter, index, session=session)
        sidecar = read_json(cdir / "chapter.json") if cdir is not None else None
        sidecar = sidecar if isinstance(sidecar, dict) else None

        # Привязка sidecar к канонической главе.
        bound_translator_chapter_id: int | None = None
        if cdir is not None:
            if sidecar is None:
                actions_for_chapter.append({"type": "create_sidecar"})
            else:
                side_uid = sidecar.get("uid")
                side_tracker = sidecar.get("tracker_chapter_id")
                if side_uid and side_uid != chapter.uid:
                    actions_for_chapter.append(
                        {
                            "type": "sidecar_uid_conflict",
                            "sidecar_uid": side_uid,
                            "chapter_uid": chapter.uid,
                        }
                    )
                elif not side_uid or side_tracker is None or int(side_tracker) != chapter.id:
                    actions_for_chapter.append({"type": "update_sidecar_links"})
                if sidecar.get("translator_chapter_id") is not None:
                    try:
                        bound_translator_chapter_id = int(sidecar["translator_chapter_id"])
                    except (TypeError, ValueError):
                        pass

        tch = tch_by_canonical.get(chapter.id)
        if tch is None and bound_translator_chapter_id is not None:
            candidate = tch_by_id.get(bound_translator_chapter_id)
            if candidate is not None and (
                candidate.canonical_chapter_id is None
                or int(candidate.canonical_chapter_id) == chapter.id
            ):
                tch = candidate
        has_link = chapter.id in existing_links
        linked_tch = existing_links.get(chapter.id)
        if linked_tch is not None:
            linked = tch_by_id.get(int(linked_tch.translator_chapter_id))
            if linked is not None:
                tch = linked

        if tch is not None:
            if not has_link or int(existing_links[chapter.id].translator_chapter_id) != int(tch.id) or (
                chapter.uid and existing_links[chapter.id].chapter_uid != chapter.uid
            ):
                actions_for_chapter.append(
                    {
                        "type": "create_or_update_chapter_link",
                        "translator_chapter_id": int(tch.id),
                    }
                )
                if apply and chapter.uid:
                    link = existing_links.get(chapter.id)
                    if link is None:
                        link = ChapterLink(
                            chapter_uid=chapter.uid,
                            series_uid=series_uids.get(chapter.series_id, ""),
                            tracker_chapter_id=chapter.id,
                            translator_chapter_id=int(tch.id),
                        )
                        session.add(link)
                        existing_links[chapter.id] = link
                    else:
                        link.chapter_uid = chapter.uid or link.chapter_uid
                        link.series_uid = series_uids.get(chapter.series_id, link.series_uid)
                        link.translator_chapter_id = int(tch.id)
            # Уже связанные страницы переводим на лучшие сканы (апскейл/ретушь).
            if apply and cdir is not None:
                try:
                    from .links import _rebind_translation_pages_to_best_source

                    rebound = _rebind_translation_pages_to_best_source(session, chapter, cdir)
                    if rebound:
                        actions_for_chapter.append(
                            {"type": "rebind_pages_to_best_source", "pages": rebound}
                        )
                except Exception:
                    pass
            # Убираем ссылки на отсутствующий/устаревший клин (производный файл).
            if apply and TranslatorPage is not None:
                for page in session.scalars(
                    select(TranslatorPage).where(TranslatorPage.chapter_id == tch.id)
                ).all():
                    if not page.clean_path:
                        continue
                    clean_missing = not Path(page.clean_path).is_file()
                    clean_stale = bool(
                        page.file_path
                        and not structure.clean_path_matches_source(page.clean_path, page.file_path)
                    )
                    if clean_missing or clean_stale:
                        page.clean_path = None
                        session.flush()
            # Связь series_links для тайтла переводчика.
            title = title_by_canonical.get(chapter.series_id)
            if title is not None and chapter.series_id not in existing_series_links:
                link_actions.append(
                    {
                        "type": "create_series_link",
                        "series_id": chapter.series_id,
                        "series_uid": series_uids.get(chapter.series_id, ""),
                        "translator_title_id": int(title.id),
                    }
                )
                if apply:
                    existing_series_links[chapter.series_id] = SeriesLink(
                        series_uid=series_uids.get(chapter.series_id, ""),
                        tracker_series_id=chapter.series_id,
                        translator_title_id=int(title.id),
                    )
                    session.add(existing_series_links[chapter.series_id])

        # Фактическое наличие исходников.
        source_stage, source_dir, source_files = structure.chapter_source_pages(cdir) if cdir else (None, None, [])
        trans_pages_count = 0
        if tch is not None and TranslatorPage is not None:
            trans_pages_count = len(
                list(session.scalars(select(TranslatorPage).where(TranslatorPage.chapter_id == tch.id)).all())
            )
        source_received = bool(source_files) or trans_pages_count > 0
        ops = structure.read_operations(cdir) if cdir is not None else {"retouch": False, "upscale": False}
        desired: dict[str, Any] = {}
        if source_received:
            desired["downloaded"] = True
            if chapter.downloaded_at is None:
                desired["downloaded_at"] = today
            desired["raw_status"] = "ready"
            if cdir is not None and source_stage == "raw" and source_dir is not None:
                desired["raw_path"] = str(cdir / "raw")
                desired["raw_pages"] = len(source_files)
            elif cdir is not None and source_stage == "translation":
                desired["raw_pages"] = len(source_files)
            elif cdir is not None and source_dir is not None:
                desired["raw_path"] = str(cdir / "raw")
                desired["raw_pages"] = len(source_files)
        else:
            if chapter.raw_status not in ("queued", "downloading") and chapter.downloaded:
                desired["downloaded"] = False
                desired["downloaded_at"] = None
            if chapter.raw_status == "ready":
                desired["raw_status"] = "none"
                desired["raw_path"] = None
                desired["raw_pages"] = None

        if tch is not None:
            translated_ready, _progress = _compute_translated(session, int(tch.id))
            # Если страниц ещё нет, но глава связана — не выставляем готовность.
            desired["translated"] = bool(translated_ready)
            if translated_ready:
                if chapter.translated_at is None:
                    desired["translated_at"] = today
            else:
                desired["translated_at"] = None
        elif not source_received and chapter.translated and not chapter.published:
            # Нет ни исходников, ни перевода — снимаем недостоверную галочку.
            desired["translated"] = False
            desired["translated_at"] = None

        changed_fields: dict[str, Any] = {}
        for field, value in desired.items():
            current = getattr(chapter, field)
            if current != value:
                changed_fields[field] = {"from": current, "to": value}
                if apply:
                    setattr(chapter, field, value)
        if changed_fields:
            actions_for_chapter.append({"type": "status", "fields": changed_fields})

        # stage_states: raw ready; флаги операций сохраняем из sidecar.
        if apply and cdir is not None and chapter.uid:
            if structure.has_any_sources(cdir):
                set_stage_state(session, chapter.uid, "raw", "ready")
            ops = structure.read_operations(cdir)
            if ops.get("retouch") or structure.has_images(cdir / "retouch"):
                set_stage_state(session, chapter.uid, "retouch", "ready")
            if ops.get("upscale") or structure.has_images(cdir / "upscale"):
                set_stage_state(session, chapter.uid, "upscale", "ready")
            if structure.has_images(structure.chapter_clean_dir(cdir)):
                set_stage_state(session, chapter.uid, "translation_clean", "ready")
            if structure.has_images(structure.chapter_translated_dir(cdir)):
                set_stage_state(session, chapter.uid, "translation_translated", "ready")

        if apply and cdir is not None and sidecar is not None:
            side_uid = sidecar.get("uid")
            if not side_uid or side_uid == chapter.uid:
                if sidecar.get("uid") != chapter.uid or sidecar.get("tracker_chapter_id") != chapter.id:
                    # Дописываем идентификаторы, сохраняя остальные поля миграции.
                    updated = dict(sidecar)
                    updated["uid"] = chapter.uid
                    updated["tracker_chapter_id"] = chapter.id
                    updated["tracker_series_id"] = chapter.series_id
                    if chapter.series_id in series_uids:
                        updated["series_uid"] = series_uids[chapter.series_id]
                    from .core import ensure_tmp_dir, write_json_atomic

                    write_json_atomic(
                        cdir / "chapter.json",
                        updated,
                        tmp_dir=ensure_tmp_dir(root_path),
                    )
                refresh_chapter_sidecar(
                    cdir,
                    root=root_path,
                    session=session,
                    chapter=chapter,
                    series=session.get(Series, chapter.series_id),
                )

        if actions_for_chapter:
            updates.append(
                {
                    "chapter_id": chapter.id,
                    "series_id": chapter.series_id,
                    "label": chapter.label,
                    "folder_path": str(cdir) if cdir else None,
                    "actions": actions_for_chapter,
                }
            )

    if apply:
        session.flush()
    by_type: dict[str, int] = {}
    for item in link_actions:
        by_type[item["type"]] = by_type.get(item["type"], 0) + 1
    for item in updates:
        for action in item["actions"]:
            by_type[action["type"]] = by_type.get(action["type"], 0) + 1
    return {
        "apply": bool(apply),
        "chapters_total": len(chapters),
        "chapters_checked": len(chapters),
        "chapters_changed": len(updates),
        "series_changes": link_actions,
        "chapters": updates,
        "summary": by_type,
    }


__all__ = [
    "connect_chapter_to_translation",
    "consolidate_all_source_dirs",
    "mark_chapter_downloaded",
    "reconcile_chapter_statuses",
    "sync_series_chapter_sources",
    "validate_image_files",
]
