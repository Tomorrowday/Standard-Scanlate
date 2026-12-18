"""Тома библиотеки: импорт, этапы raw/retouch/upscale, разметка и разбиение на главы.

Том живёт внутри папки серии::

    <library_root>/series/<серия>/volumes/<том>/
      volume.json
      raw/ retouch/ upscale/

Апскейл и чистка сканов работают над томом как над обычным проектом (папка
этапа), а затем том размечается маркерами начала глав и разбивается в
``series/<серия>/chapters/<Глава NNN>/`` с одновременной регистрацией главы
в переводчике (``translator_chapters``/``pages``/``chapter_links``).
"""
from __future__ import annotations

import re
import shutil
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from scanlate.tracker.models import Chapter, ChapterLink, Series, Volume, utcnow
from scanlate.tracker.parsing import make_manual_label

from .core import (
    IMAGE_EXTENSIONS,
    LibraryError,
    _delete_path,
)
from .core import (
    _sidecar_operations,
    delete_stage_state,
    ensure_chapter_dir,
    ensure_series_dir,
    ensure_tmp_dir,
    ensure_uid,
    ensure_within_root,
    new_uid,
    parse_chapter_number,
    read_json,
    refresh_chapter_sidecar,
    resolve_library_root,
    sanitize_name,
    set_sidecar_operation,
    set_stage_state,
    stage_dir,
    stage_stats,
    tree_stats,
    write_json_atomic,
)
from .links import ensure_translator_title_orm

VOLUME_STAGES = ("raw", "retouch", "upscale")


def _natural_key(value: str) -> list[tuple[int, Any]]:
    return [
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in re.split(r"(\d+)", value)
        if part
    ]


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _image_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    try:
        files = [
            p
            for p in directory.iterdir()
            if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in IMAGE_EXTENSIONS
        ]
    except OSError:
        return []
    files.sort(key=lambda p: _natural_key(p.name))
    return files


def volumes_dir_for_series(series_dir: str | Path) -> Path:
    return Path(series_dir) / "volumes"


def volume_dir_name(number: Any = None, label: str | None = None) -> str:
    parsed = parse_chapter_number(number) if number is not None else None
    if parsed is not None:
        try:
            ds = format(Decimal(str(parsed)).normalize(), "f")
            if "." in ds:
                whole, frac = ds.split(".", 1)
                return sanitize_name(f"Том {int(whole):03d}.{frac}")
            return sanitize_name(f"Том {int(Decimal(ds)):03d}")
        except (ValueError, InvalidOperation):
            pass
    if label:
        return sanitize_name(f"Том — {label}", max_len=90)
    return "Том"


def volume_display_label(number: Any = None, label: str | None = None) -> str:
    if label and str(label).strip():
        return str(label).strip()
    parsed = parse_chapter_number(number) if number is not None else None
    if parsed is not None:
        return f"Том {parsed:g}"
    return volume_dir_name(number, label)


def ensure_volume_dir(
    session: Session,
    root: str | Path,
    volume: Volume,
    *,
    series: Series | None = None,
    create: bool = True,
) -> Path:
    root_path = Path(root).expanduser().resolve(strict=False)
    if series is None:
        series = session.get(Series, volume.series_id)
    if series is None:
        raise LibraryError("Тайтл тома не найден")
    if not volume.uid:
        volume.uid = new_uid()
    series_dir = ensure_series_dir(session, root_path, series, create=create)
    vroot = volumes_dir_for_series(series_dir)

    if volume.folder_path:
        try:
            existing = ensure_within_root(volume.folder_path, root_path)
            if existing.is_dir() and existing.parent.parent == series_dir:
                if create:
                    existing.mkdir(parents=True, exist_ok=True)
                    refresh_volume_sidecar(existing, root=root_path, session=session, volume=volume, series=series, create=True)
                return existing
        except LibraryError:
            pass
    # Поиск по uid в sidecar.
    if vroot.is_dir():
        for child in sorted(vroot.iterdir(), key=lambda p: p.name):
            if not child.is_dir():
                continue
            side = read_json(child / "volume.json")
            if isinstance(side, dict) and side.get("uid") == volume.uid:
                if create:
                    volume.folder_path = str(child)
                    refresh_volume_sidecar(child, root=root_path, session=session, volume=volume, series=series, create=True)
                return child
    proposed = volume_dir_name(volume.number, volume.label if volume.number is None else None)
    name = proposed
    counter = 2
    while vroot.is_dir() and any(p.name.casefold() == name.casefold() for p in vroot.iterdir() if p.is_dir()):
        name = sanitize_name(f"{proposed} ({counter})")
        counter += 1
    target = vroot / name
    if create:
        target.mkdir(parents=True, exist_ok=True)
        volume.folder_path = str(target)
        refresh_volume_sidecar(target, root=root_path, session=session, volume=volume, series=series, create=True)
    return target


def volume_stage_presence(volume_dir: str | Path) -> dict[str, bool]:
    cdir = Path(volume_dir)
    return {
        stage: bool(stage_stats(cdir, stage)["present"]) for stage in VOLUME_STAGES
    }


def refresh_volume_sidecar(
    volume_dir: str | Path,
    *,
    root: str | Path,
    session: Session | None = None,
    volume: Volume | None = None,
    series: Series | None = None,
    create: bool = False,
) -> dict[str, Any] | None:
    vdir = Path(volume_dir)
    path = vdir / "volume.json"
    existing = read_json(path)
    payload = dict(existing) if isinstance(existing, dict) else {}
    if volume is None and session is not None and payload.get("tracker_volume_id") is not None:
        volume = session.get(Volume, int(payload["tracker_volume_id"]))
    if volume is not None and series is None and session is not None:
        series = session.get(Series, volume.series_id)
    if create or payload:
        payload.setdefault("schema_version", 1)
        if volume is not None:
            payload.update(
                {
                    "uid": volume.uid or payload.get("uid") or new_uid(),
                    "tracker_volume_id": volume.id,
                    "tracker_series_id": volume.series_id,
                    "number": int(volume.number)
                    if volume.number is not None and float(volume.number).is_integer()
                    else volume.number,
                    "label": volume.label,
                }
            )
            if series is not None:
                payload["series_uid"] = series.uid or payload.get("series_uid")
                payload["tracker_series_id"] = series.id
        payload["slug"] = vdir.name
        ops = _sidecar_operations(
            session,
            (volume.uid if volume is not None else None) or payload.get("uid"),
            payload,
        )
        payload["operations"] = ops
        payload["stages"] = {
            **volume_stage_presence(vdir),
            "retouch": bool(ops["retouch"]),
            "upscale": bool(ops["upscale"]),
        }
        payload["updated_at"] = _now_iso()
        if payload != existing or not path.is_file():
            write_json_atomic(path, payload, tmp_dir=ensure_tmp_dir(root))
        return payload
    return None


def refresh_volume_sidecar_file(volume_dir: str | Path, root: str | Path) -> dict[str, Any] | None:
    vdir = Path(volume_dir)
    if not vdir.is_dir():
        return None
    return refresh_volume_sidecar(vdir, root=root, create=False)


def volume_pages(volume_dir: str | Path) -> list[dict[str, Any]]:
    """Текущие страницы тома из единой папки raw.

    Для старых томов, ещё не свёрнутых миграцией, читается лучший legacy-этап
    (retouch > upscale > raw)."""
    vdir = Path(volume_dir)
    raw = _image_files(vdir / "raw")
    if raw:
        base = raw
        base_dir = vdir / "raw"
    elif _image_files(vdir / "retouch"):
        base = _image_files(vdir / "retouch")
        base_dir = vdir / "retouch"
    elif _image_files(vdir / "upscale"):
        base = _image_files(vdir / "upscale")
        base_dir = vdir / "upscale"
    else:
        return []
    pages: list[dict[str, Any]] = []
    for index, source in enumerate(base):
        try:
            stat = source.stat()
            mtime = stat.st_mtime_ns
            size = stat.st_size
        except OSError:
            mtime = 0
            size = 0
        pages.append(
            {
                "index": index,
                "filename": source.name,
                "source_name": source.name,
                "path": str(source),
                "raw_path": str(vdir / "raw" / source.name),
                "stage": "raw",
                "size": size,
                "mtime_ns": mtime,
            }
        )
    return pages


def _volume_stage_summaries(volume_dir: Path) -> dict[str, dict[str, Any]]:
    stages: dict[str, dict[str, Any]] = {}
    for stage in VOLUME_STAGES:
        info = stage_stats(volume_dir, stage)
        info["pages"] = len(_image_files(volume_dir / stage))
        stages[stage] = info
    return stages


def volume_info(
    session: Session,
    root: str | Path,
    volume: Volume,
    *,
    series: Series | None = None,
    with_pages: bool = False,
) -> dict[str, Any]:
    root_path = Path(root).expanduser().resolve(strict=False)
    if series is None:
        series = session.get(Series, volume.series_id)
    if series is None:
        raise LibraryError("Тайтл тома не найден")
    vdir = ensure_volume_dir(session, root_path, volume, series=series, create=False)
    exists = vdir.is_dir()
    stages = _volume_stage_summaries(vdir) if exists else {
        stage: {
            "stage": stage,
            "path": str(vdir / stage),
            "exists": False,
            "present": False,
            "files": 0,
            "bytes": 0,
            "pages": 0,
        }
        for stage in VOLUME_STAGES
    }
    sidecar = read_json(vdir / "volume.json") if exists else None
    sidecar = sidecar if isinstance(sidecar, dict) else {}
    ops = _sidecar_operations(session, volume.uid, sidecar)
    for op_stage in ("retouch", "upscale"):
        if op_stage in stages:
            stages[op_stage]["present"] = bool(
                ops.get(op_stage) or stages[op_stage].get("legacy")
            )
            stages[op_stage]["exists"] = bool(
                ops.get(op_stage) or stages[op_stage].get("legacy")
            )
            stages[op_stage]["applied"] = bool(ops.get(op_stage))
    pages = volume_pages(vdir) if exists else []
    markers = sidecar.get("chapter_markers")
    markers = markers if isinstance(markers, list) else []
    result: dict[str, Any] = {
        "volume_id": volume.id,
        "uid": volume.uid,
        "series_id": volume.series_id,
        "series_uid": series.uid,
        "series_title": series.title_ru or series.title_original,
        "number": volume.number,
        "label": volume.label,
        "folder_path": str(vdir) if exists else (volume.folder_path or str(vdir)),
        "folder_exists": exists,
        "operations": ops,
        "stages": stages,
        "pages_count": len(pages),
        "source_stage": "raw" if pages else None,
        "chapter_markers": markers,
        "split_completed_at": sidecar.get("split_completed_at"),
        "clean_project_id": _clean_pid(volume.uid) if volume.uid else None,
        "total_bytes": sum(int(stages[s]["bytes"]) for s in VOLUME_STAGES),
        "total_files": sum(int(stages[s]["files"]) for s in VOLUME_STAGES),
    }
    if with_pages:
        result["pages"] = [
            {
                "index": page["index"],
                "filename": page["filename"],
                "stage": page["stage"],
                "size": page["size"],
                "mtime_ns": page["mtime_ns"],
                "url": f"/api/volumes/{volume.id}/pages/{page['index']}/image?v={page['mtime_ns']}",
                "thumb_url": f"/api/volumes/{volume.id}/pages/{page['index']}/thumb?v={page['mtime_ns']}",
            }
            for page in pages
        ]
    return result


def _clean_pid(uid: str) -> str:
    import hashlib

    return hashlib.sha1(f"library:{uid}".encode("utf-8")).hexdigest()[:12]


def list_volumes(
    session: Session,
    root: str | Path,
    *,
    series_id: int | None = None,
) -> list[dict[str, Any]]:
    statement = select(Volume).order_by(Volume.series_id, Volume.number, Volume.id)
    if series_id is not None:
        statement = statement.where(Volume.series_id == series_id)
    volumes = list(session.scalars(statement).all())
    result = []
    for volume in volumes:
        series = session.get(Series, volume.series_id)
        if series is None:
            continue
        try:
            result.append(volume_info(session, root, volume, series=series))
        except Exception:
            continue
    result.sort(key=lambda v: (v["series_id"], v["number"] is None, v["number"] or 0.0, v["volume_id"]))
    return result


def _flatten_source_images(
    session: Session,
    root: str | Path,
    series: Series,
    source: Path,
) -> list[Path]:
    if not source.is_dir():
        raise LibraryError(f"Папка тома не найдена: {source}")
    direct = _image_files(source)
    if direct:
        return direct
    excluded = {"raw", "retouch", "upscale", "final", "translation", "clean", "translated", ".git", "__pycache__"}
    found: list[tuple[str, Path]] = []
    for path in source.rglob("*"):
        if not path.is_file():
            continue
        rel_parts = [part.lower() for part in path.relative_to(source).parts[:-1]]
        if any(part in excluded for part in rel_parts):
            continue
        if path.suffix.lower() in IMAGE_EXTENSIONS and not path.name.startswith("."):
            found.append((str(path.relative_to(source)).replace("\\", "/"), path))
    found.sort(key=lambda item: _natural_key(item[0]))
    return [p for _, p in found]


def import_volume(
    session: Session,
    root: str | Path,
    series_id: int,
    source_path: str | Path,
    *,
    number: Any = None,
    label: str | None = None,
) -> dict[str, Any]:
    """Импортирует папку с целым томом в ``series/<серия>/volumes/<том>/raw``."""
    root_path = Path(root).expanduser().resolve(strict=False)
    series = session.get(Series, series_id)
    if series is None:
        raise LibraryError("Тайтл не найден")
    source = Path(str(source_path).strip().strip('"')).expanduser()
    if not source.is_absolute():
        source = (Path.cwd() / source).resolve()
    else:
        source = source.resolve()
    images = _flatten_source_images(session, root_path, series, source)
    if not images:
        raise LibraryError("В папке тома не найдено изображений")

    parsed = parse_chapter_number(number) if number is not None else None
    volume_label = volume_display_label(parsed, label)
    volume = Volume(
        uid=new_uid(),
        series_id=series.id,
        number=parsed,
        label=volume_label,
    )
    ensure_uid(session, series)
    session.add(volume)
    session.flush()
    vdir = ensure_volume_dir(session, root_path, volume, series=series, create=True)
    raw_dir = ensure_within_root(vdir / "raw", root_path)
    if raw_dir.exists() and any(raw_dir.iterdir()):
        raise LibraryError(f"Папка raw тома уже не пуста: {raw_dir}")
    raw_dir.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    try:
        for index, src in enumerate(images, start=1):
            safe_stem = sanitize_name(src.stem, max_len=70)
            prefix = f"{index:04d}"
            candidate = f"{prefix}_{safe_stem}{src.suffix.lower()}"
            if candidate.casefold() in {n.casefold() for n in names}:
                candidate = f"{prefix}{src.suffix.lower()}"
            shutil.copy2(src, raw_dir / candidate)
            names.append(candidate)
    except Exception:
        shutil.rmtree(vdir, ignore_errors=True)
        raise
    volume.folder_path = str(vdir)
    if series.uid:
        set_stage_state(
            session,
            volume.uid or "",
            "raw",
            "ready",
            details={"files": len(names), "source": "import", "source_path": str(source)},
        )
    # Сохраняем маркеры глав, если они уже были в volume.json (не затираем).
    refresh_volume_sidecar(vdir, root=root_path, session=session, volume=volume, series=series, create=True)
    side = read_json(vdir / "volume.json")
    side = dict(side) if isinstance(side, dict) else {}
    side["source_path"] = str(source)
    side["pages_count"] = len(names)
    write_json_atomic(vdir / "volume.json", side, tmp_dir=ensure_tmp_dir(root_path))
    session.flush()
    return volume_info(session, root_path, volume, series=series)


def save_volume_markers(
    session: Session,
    root: str | Path,
    volume_id: int,
    markers: list[dict[str, Any]],
) -> dict[str, Any]:
    root_path = Path(root).expanduser().resolve(strict=False)
    volume = session.get(Volume, volume_id)
    if volume is None:
        raise LibraryError("Том не найден")
    series = session.get(Series, volume.series_id)
    if series is None:
        raise LibraryError("Тайтл тома не найден")
    vdir = ensure_volume_dir(session, root_path, volume, series=series, create=False)
    if not vdir.is_dir():
        raise LibraryError("Папка тома не найдена")
    clean: list[dict[str, Any]] = []
    for item in markers:
        if not isinstance(item, dict):
            continue
        number = str(item.get("number") or "").strip()
        label = str(item.get("label") or "").strip()
        if not number and not label:
            continue
        try:
            start_page = int(item.get("start_page"))
        except (TypeError, ValueError):
            raise LibraryError("Некорректный номер стартовой страницы главы")
        entry: dict[str, Any] = {
            "number": number or label,
            "start_page": start_page,
        }
        if label:
            entry["label"] = label
        title = str(item.get("title") or "").strip()
        if title:
            entry["title"] = title
        clean.append(entry)
    clean.sort(key=lambda m: m["start_page"])
    side_path = vdir / "volume.json"
    side = read_json(side_path)
    side = dict(side) if isinstance(side, dict) else {}
    side["chapter_markers"] = clean
    side["updated_at"] = _now_iso()
    write_json_atomic(side_path, side, tmp_dir=ensure_tmp_dir(root_path))
    return volume_info(session, root_path, volume, series=series)


def _legacy_split_volume(
    session: Session,
    root: str | Path,
    volume_id: int,
    markers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Устаревшая реализация разбиения (оставлена только для истории)."""
    from scanlate.translator.models import Page as TranslatorPage, TranslatorChapter

    root_path = Path(root).expanduser().resolve(strict=False)
    volume = session.get(Volume, volume_id)
    if volume is None:
        raise LibraryError("Том не найден")
    series = session.get(Series, volume.series_id)
    if series is None:
        raise LibraryError("Тайтл тома не найден")
    vdir = ensure_volume_dir(session, root_path, volume, series=series, create=False)
    if not vdir.is_dir():
        raise LibraryError("Папка тома не найдена")
    pages = volume_pages(vdir)
    if not pages:
        raise LibraryError("В томе нет страниц")
    if markers is not None:
        volume_info_data = save_volume_markers(session, root_path, volume_id, markers)
        markers = volume_info_data["chapter_markers"]
    else:
        side = read_json(vdir / "volume.json")
        side = side if isinstance(side, dict) else {}
        markers = side.get("chapter_markers") if isinstance(side.get("chapter_markers"), list) else []
    if not markers:
        raise LibraryError("Не заданы маркеры начала глав")
    normalized = []
    for item in markers:
        try:
            start = int(item.get("start_page"))
        except (TypeError, ValueError):
            raise LibraryError("Некорректная стартовая страница главы")
        number_text = str(item.get("number") or item.get("label") or "").strip()
        if not number_text:
            raise LibraryError("У главы не указан номер")
        normalized.append(
            {
                "number": number_text,
                "label": str(item.get("label") or "").strip() or None,
                "title": str(item.get("title") or "").strip() or None,
                "start_page": start,
            }
        )
    normalized.sort(key=lambda m: m["start_page"])
    if normalized[0]["start_page"] != 0:
        raise LibraryError("Первая глава должна начинаться со страницы 1 (start_page=0)")
    seen_starts: set[int] = set()
    for marker in normalized:
        if marker["start_page"] < 0 or marker["start_page"] >= len(pages):
            raise LibraryError(
                f"Стартовая страница главы {marker['number']} вне диапазона (в томе {len(pages)} стр.)"
            )
        if marker["start_page"] in seen_starts:
            raise LibraryError("Две главы не могут начинаться с одной страницы")
        seen_starts.add(marker["start_page"])
    # Проверяем дубликаты глав заранее, до копирования файлов.
    prepared: list[dict[str, Any]] = []
    for index, marker in enumerate(normalized):
        end = normalized[index + 1]["start_page"] if index + 1 < len(normalized) else len(pages)
        number_value = parse_chapter_number(marker["number"])
        kind = "regular" if number_value is not None else "special"
        number_for_db = number_value if number_value is not None else None
        if number_for_db is not None:
            existing = session.scalar(
                select(Chapter).where(
                    Chapter.series_id == series.id,
                    Chapter.kind == "regular",
                    Chapter.number == number_for_db,
                )
            )
        else:
            existing = session.scalar(
                select(Chapter).where(
                    Chapter.series_id == series.id,
                    Chapter.kind == "special",
                    Chapter.label == (marker["label"] or marker["number"]),
                )
            )
        if existing is not None:
            raise LibraryError(
                f"Глава {number_for_db if number_for_db is not None else marker['number']} уже есть в этом тайтле"
            )
        label = marker["label"] or make_manual_label(number_for_db, marker["title"])
        chapter_label_text = str(number_value) if number_value is not None else marker["number"]
        prepared.append(
            {
                **marker,
                "end_page": end,
                "number_value": number_for_db,
                "kind": kind,
                "db_label": label,
                "chapter_number_text": chapter_label_text,
            }
        )

    title = ensure_translator_title_orm(session, root_path, series)
    created: list[dict[str, Any]] = []
    today = date.today()
    now = utcnow()
    try:
        for item in prepared:
            chapter = Chapter(
                uid=new_uid(),
                series_id=series.id,
                number=item["number_value"],
                label=item["db_label"],
                title=item["title"],
                kind=item["kind"],
                released=True,
                released_at=today,
                first_seen_at=now,
                downloaded=True,
                downloaded_at=today,
                translated=False,
                published=False,
                access_status="unknown",
                raw_status="ready",
                raw_source="manual",
            )
            session.add(chapter)
            session.flush()
            cdir = ensure_chapter_dir(session, root_path, chapter, series=series, create=True)
            raw_dir = ensure_within_root(cdir / "raw", root_path)
            stages_to_mirror: set[str] = set()
            raw_dir.mkdir(parents=True, exist_ok=True)
            selected = pages[item["start_page"]: item["end_page"]]
            names: list[str] = []
            for local_index, page in enumerate(selected, start=1):
                src = Path(page["path"])
                ext = src.suffix.lower()
                name = f"{local_index:03d}{ext}"
                names.append(name)
                shutil.copy2(src, raw_dir / name)
                if page["stage"] in ("retouch", "upscale"):
                    stages_to_mirror.add(page["stage"])
                    mirror_dir = ensure_within_root(cdir / page["stage"], root_path)
                    mirror_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, mirror_dir / name)
            chapter.raw_path = str(raw_dir)
            chapter.raw_pages = len(names)
            chapter.raw_downloaded_at = now
            chapter.downloaded = True
            chapter.downloaded_at = chapter.downloaded_at or today
            if chapter.uid:
                set_stage_state(
                    session,
                    chapter.uid,
                    "raw",
                    "ready",
                    details={"files": len(names), "source": "volume_split", "volume_id": volume.id},
                )

            tch = TranslatorChapter(
                canonical_chapter_id=chapter.id,
                title_id=int(title.id),
                chapter_number=item["chapter_number_text"],
                folder_path=str(cdir),
            )
            session.add(tch)
            session.flush()
            for page_number, name in enumerate(names, start=1):
                session.add(
                    TranslatorPage(
                        chapter_id=int(tch.id),
                        page_number=page_number,
                        file_path=str(raw_dir / name),
                        status="raw",
                    )
                )
            if chapter.uid and series.uid:
                session.add(
                    ChapterLink(
                        chapter_uid=chapter.uid,
                        series_uid=series.uid,
                        tracker_chapter_id=chapter.id,
                        translator_chapter_id=int(tch.id),
                    )
                )
            session.flush()
            refresh_chapter_sidecar(
                cdir, root=root_path, session=session, chapter=chapter, series=series
            )
            created.append(
                {
                    "chapter_id": chapter.id,
                    "uid": chapter.uid,
                    "translator_chapter_id": int(tch.id),
                    "translator_title_id": int(title.id),
                    "number": chapter.number,
                    "label": chapter.label,
                    "pages": len(names),
                    "start_page": item["start_page"],
                    "end_page": item["end_page"],
                    "folder_path": str(cdir),
                    "stages": sorted(stages_to_mirror),
                }
            )
    except Exception:
        # Транзакцию откатит вызывающий слой; файлы-сироты уберём.
        for item in created:
            shutil.rmtree(Path(item["folder_path"]), ignore_errors=True)
        raise

    side_path = vdir / "volume.json"
    side = read_json(side_path)
    side = dict(side) if isinstance(side, dict) else {}
    side["chapter_markers"] = normalized
    side["split_completed_at"] = _now_iso()
    side["split_chapters"] = [
        {"chapter_id": c["chapter_id"], "number": c["number"], "label": c["label"], "pages": c["pages"]}
        for c in created
    ]
    write_json_atomic(side_path, side, tmp_dir=ensure_tmp_dir(root_path))
    refresh_volume_sidecar(vdir, root=root_path, session=session, volume=volume, series=series)
    return {
        "volume": volume_info(session, root_path, volume, series=series),
        "chapters": created,
    }


def _split_page_hash(volume_uid: str, start: int, end: int, selected: list[dict[str, Any]]) -> str:
    import hashlib

    digest = hashlib.sha256()
    digest.update(f"{volume_uid}:{start}:{end}".encode("utf-8"))
    for page in selected:
        digest.update(
            f"|{page.get('filename')}|{page.get('stage')}|{page.get('mtime_ns')}|{page.get('size')}".encode("utf-8")
        )
    return digest.hexdigest()[:24]


def _normalize_split_markers(markers: list[dict[str, Any]], total_pages: int) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in markers:
        if not isinstance(item, dict):
            raise LibraryError("Некорректный маркер главы")
        try:
            start = int(item.get("start_page"))
        except (TypeError, ValueError):
            raise LibraryError("Некорректная стартовая страница главы")
        number_text = str(item.get("number") or item.get("label") or "").strip()
        if not number_text:
            raise LibraryError("У главы не указан номер")
        entry: dict[str, Any] = {
            "number": number_text,
            "label": str(item.get("label") or "").strip() or None,
            "title": str(item.get("title") or "").strip() or None,
            "start_page": start,
        }
        action = str(item.get("action") or "").strip().lower()
        if action in ("append", "replace"):
            entry["action"] = action
        normalized.append(entry)
    normalized.sort(key=lambda m: m["start_page"])
    if not normalized:
        raise LibraryError("Не заданы маркеры начала глав")
    if normalized[0]["start_page"] != 0:
        raise LibraryError("Первая глава должна начинаться со страницы 1 (start_page=0)")
    seen: set[int] = set()
    for marker in normalized:
        if marker["start_page"] < 0 or marker["start_page"] >= total_pages:
            raise LibraryError(
                f"Стартовая страница главы {marker['number']} вне диапазона (в томе {total_pages} стр.)"
            )
        if marker["start_page"] in seen:
            raise LibraryError("Две главы не могут начинаться с одной страницы")
        seen.add(marker["start_page"])
    return normalized


def _find_existing_chapter(
    session: Session, series_id: int, number_value: float | None, kind: str, label: str, number_text: str
) -> Chapter | None:
    if number_value is not None:
        return session.scalar(
            select(Chapter).where(
                Chapter.series_id == series_id,
                Chapter.kind == "regular",
                Chapter.number == number_value,
            )
        )
    return session.scalar(
        select(Chapter).where(
            Chapter.series_id == series_id,
            Chapter.kind == "special",
            Chapter.label == label,
        )
    ) or session.scalar(
        select(Chapter).where(
            Chapter.series_id == series_id,
            Chapter.kind == "special",
            Chapter.label == number_text,
        )
    )


def _chapter_has_files(session: Session, root_path: Path, chapter: Chapter) -> bool:
    from scanlate.library.core import chapter_dir_existing, scan_library
    from scanlate.library.paths import chapter_source_pages

    cdir = chapter_dir_existing(root_path, chapter, scan_library(root_path), session=session)
    if cdir is not None:
        _stage, _dir, files = chapter_source_pages(cdir)
        if files:
            return True
    try:
        from scanlate.translator.models import Page as TranslatorPage
        from scanlate.translator.models import TranslatorChapter

        tch = session.scalar(
            select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == chapter.id)
        )
        if tch is not None:
            return bool(
                list(session.scalars(select(TranslatorPage).where(TranslatorPage.chapter_id == tch.id)).all())
            )
    except Exception:
        pass
    return False


def _split_translation_mode_ok(
    translation_mode: str,
    selected: list[dict[str, Any]],
    volume_ops: dict[str, bool] | None = None,
) -> str | None:
    if translation_mode not in ("auto", "after_upscale", "without_upscale", "none"):
        return f"Неизвестный режим перевода при разбиении: {translation_mode}"
    ops = volume_ops or {}
    if translation_mode == "after_upscale" and not ops.get("upscale"):
        return "Режим «после апскейла» требует, чтобы том был апскейлен."
    if translation_mode == "without_upscale" and ops.get("upscale"):
        return "Том уже апскейлен: исходников без апскейла не осталось, выберите обычный перевод."
    if not selected:
        return "В главе нет страниц для перевода."
    return None


def _copy_split_pages_to_dir(
    chapter_dir: Path,
    selected: list[dict[str, Any]],
    *,
    start_index: int,
    added_files: list[Path],
    include_raw: bool | None = None,
) -> list[dict[str, Any]]:
    """Копирует актуальные страницы диапазона в единственную папку raw главы."""
    out: list[dict[str, Any]] = []
    for offset, page in enumerate(selected):
        local_index = start_index + offset
        chosen_src = Path(page["path"])
        page_ext = chosen_src.suffix.lower() or ".png"
        dst = chapter_dir / "raw" / f"{local_index:03d}{page_ext}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(chosen_src, dst)
        added_files.append(dst)
        out.append(
            {
                "local_index": local_index,
                "raw": dst,
                "stage": "raw",
                "source": dst,
                "source_stage": "raw",
            }
        )
    return out


def _mark_split_chapter_source(
    session: Session,
    chapter: Chapter,
    chapter_dir: Path,
    *,
    volume: Volume,
    copied: list[dict[str, Any]],
    mark_downloaded,
) -> None:
    """Отмечает главу скачанной по лучшему фактическому комплекту страниц."""
    from scanlate.library.paths import chapter_source_pages

    stage, source_dir, files = chapter_source_pages(chapter_dir)
    if source_dir is None or not files:
        raise LibraryError("После разбиения не найдены страницы главы")
    mark_downloaded(
        session,
        chapter,
        source_dir,
        pages=len(files),
        source="volume_split",
        source_stage=stage if stage in ("raw", "retouch", "upscale") else "raw",
        details={"files": len(copied), "source": "volume_split", "volume_id": volume.id},
    )


def _starting_page_index(chapter_dir: Path) -> int:
    highest = 0
    for path in _image_files(chapter_dir / "raw"):
        match = re.match(r"^(\d+)", path.stem)
        if match:
            highest = max(highest, int(match.group(1)))
    if highest:
        return highest + 1
    return len(_image_files(chapter_dir / "raw")) + 1


def _replace_translator_pages(session: Session, chapter: Chapter, chapter_dir: Path) -> int:
    from scanlate.library.paths import TRANSLATION_SOURCE_PRIORITY, chapter_source_pages
    from scanlate.translator.models import Page as TranslatorPage, TranslatorChapter

    tch = session.scalar(
        select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == chapter.id)
    )
    if tch is None:
        return 0
    for page in session.scalars(select(TranslatorPage).where(TranslatorPage.chapter_id == tch.id)).all():
        session.delete(page)
    session.flush()
    _stage, _dir, files = chapter_source_pages(chapter_dir, priority=TRANSLATION_SOURCE_PRIORITY)
    for number, src in enumerate(files, start=1):
        session.add(
            TranslatorPage(
                chapter_id=int(tch.id),
                page_number=number,
                file_path=str(src),
                status="raw",
            )
        )
    return len(files)


def _append_translator_pages(session: Session, chapter: Chapter, copied: list[dict[str, Any]]) -> int:
    from scanlate.translator.models import Page as TranslatorPage, TranslatorChapter

    tch = session.scalar(
        select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == chapter.id)
    )
    if tch is None:
        return 0
    existing = list(session.scalars(select(TranslatorPage).where(TranslatorPage.chapter_id == tch.id)).all())
    next_number = max((int(p.page_number or 0) for p in existing), default=0) + 1
    for item in copied:
        session.add(
            TranslatorPage(
                chapter_id=int(tch.id),
                page_number=next_number,
                file_path=str(item["source"]),
                status="raw",
            )
        )
        next_number += 1
    if existing:
        chapter.translated = False
        chapter.translated_at = None
    return len(copied)


def _backup_chapter_dirs(chapter_dir: Path, backup_root: Path, tag: str) -> list[tuple[Path, Path]]:
    backups: list[tuple[Path, Path]] = []
    for name in ("raw", "retouch", "upscale", "clean", "translated", "final"):
        src = chapter_dir / name
        if src.exists():
            dst = backup_root / f"{tag}-{name}"
            parent = src.parent
            # сначала копируем в backup (чтобы не оставить главу без папки при сбое)
            if src.is_dir():
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
            backups.append((src, dst))
    return backups


def _activate_replace_backups(backups: list[tuple[Path, Path]]) -> None:
    """Убирает старые папки главы после успешного копирования (бэкапы уже сняты)."""
    for src, _dst in backups:
        if src.is_dir():
            shutil.rmtree(src, ignore_errors=True)
        elif src.exists():
            try:
                src.unlink()
            except OSError:
                pass


def _restore_backups(backups: list[tuple[Path, Path]]) -> None:
    for src, dst in reversed(backups):
        if not dst.exists():
            continue
        if src.exists():
            if src.is_dir():
                shutil.rmtree(src, ignore_errors=True)
            else:
                try:
                    src.unlink()
                except OSError:
                    pass
        src.parent.mkdir(parents=True, exist_ok=True)
        if dst.is_dir():
            shutil.copytree(dst, src)
        else:
            shutil.copy2(dst, src)


def split_volume(
    session: Session,
    root: str | Path,
    volume_id: int,
    markers: list[dict[str, Any]] | None = None,
    *,
    confirm: bool = False,
    existing_action: str = "auto",
    translation_mode: str = "auto",
) -> dict[str, Any]:
    """Разбивает том на главы с предпросмотром/подтверждением и защитой от дублей."""
    from scanlate.library.lifecycle import (
        connect_chapter_to_translation,
        mark_chapter_downloaded,
    )
    from scanlate.library.paths import IMAGE_EXTENSIONS as _IMG  # noqa: F401

    root_path = Path(root).expanduser().resolve(strict=False)
    volume = session.get(Volume, volume_id)
    if volume is None:
        raise LibraryError("Том не найден")
    series = session.get(Series, volume.series_id)
    if series is None:
        raise LibraryError("Тайтл тома не найден")
    vdir = ensure_volume_dir(session, root_path, volume, series=series, create=False)
    if not vdir.is_dir():
        raise LibraryError("Папка тома не найдена")
    pages = volume_pages(vdir)
    if not pages:
        raise LibraryError("В томе нет страниц")
    if markers is None:
        side = read_json(vdir / "volume.json")
        side = side if isinstance(side, dict) else {}
        markers = side.get("chapter_markers") if isinstance(side.get("chapter_markers"), list) else []
    if not markers:
        raise LibraryError("Не заданы маркеры начала глав")
    normalized = _normalize_split_markers(markers, len(pages))
    if existing_action not in ("auto", "append", "replace"):
        raise LibraryError(f"Неизвестное действие для существующей главы: {existing_action}")

    side_path = vdir / "volume.json"
    side = read_json(side_path)
    side = dict(side) if isinstance(side, dict) else {}
    if (vdir / "retouch").is_dir() or (vdir / "upscale").is_dir():
        from .lifecycle import _remap_translator_pages
        from .operations import consolidate_source_dirs

        compacted = consolidate_source_dirs(vdir)
        if compacted.get("changed"):
            _remap_translator_pages(session, compacted.get("path_map") or {})
            for op_stage, applied in (compacted.get("operations") or {}).items():
                if applied:
                    set_sidecar_operation(vdir, op_stage, True, root=root_path)
                    if volume.uid:
                        set_stage_state(session, volume.uid, op_stage, "ready")
            refresh_volume_sidecar(vdir, root=root_path, session=session, volume=volume, series=series)
            side = read_json(side_path)
            side = dict(side) if isinstance(side, dict) else side
    volume_ops = _sidecar_operations(session, volume.uid, side)
    applied_ranges: list[dict[str, Any]] = [
        dict(item) for item in (side.get("applied_ranges") or []) if isinstance(item, dict)
    ]
    volume_key = volume.uid or str(volume.id)

    entries: list[dict[str, Any]] = []
    for index, marker in enumerate(normalized):
        end = normalized[index + 1]["start_page"] if index + 1 < len(normalized) else len(pages)
        selected = pages[marker["start_page"]:end]
        number_value = parse_chapter_number(marker["number"])
        kind = "regular" if number_value is not None else "special"
        db_label = marker["label"] or make_manual_label(number_value, marker["title"])
        chapter_number_text = str(number_value) if number_value is not None else marker["number"]
        source_hash = _split_page_hash(volume_key, marker["start_page"], end, selected)
        signature = f"{volume_key}:{marker['start_page']}:{end}:{source_hash}"
        existing = _find_existing_chapter(
            session, series.id, number_value, kind, db_label, marker["number"]
        )
        action = "create"
        idempotent = False
        applied = next((r for r in applied_ranges if r.get("signature") == signature), None)
        if applied and applied.get("chapter_id") is not None:
            recorded = session.get(Chapter, int(applied["chapter_id"]))
            if recorded is not None:
                existing = recorded
                action = "skip"
                idempotent = True
        elif existing is not None:
            marker_action = marker.get("action")
            if marker_action in ("append", "replace"):
                action = marker_action
            elif existing_action in ("append", "replace"):
                action = existing_action
            else:
                action = "replace" if _chapter_has_files(session, root_path, existing) else "append"
        entries.append(
            {
                "marker": marker,
                "start_page": marker["start_page"],
                "end_page": end,
                "selected": selected,
                "number_value": number_value,
                "kind": kind,
                "db_label": db_label,
                "chapter_number_text": chapter_number_text,
                "source_hash": source_hash,
                "signature": signature,
                "existing": existing,
                "action": action,
                "idempotent": idempotent,
            }
        )

    for entry in entries:
        if entry["action"] == "skip":
            continue
        error = _split_translation_mode_ok(translation_mode, entry["selected"], volume_ops)
        if error:
            raise LibraryError(error)

    def _entry_preview(entry: dict[str, Any]) -> dict[str, Any]:
        existing = entry["existing"]
        return {
            "number": entry["marker"]["number"],
            "label": entry["db_label"],
            "title": entry["marker"]["title"],
            "start_page": entry["start_page"],
            "end_page": entry["end_page"],
            "pages": len(entry["selected"]),
            "action": entry["action"],
            "idempotent": entry["idempotent"],
            "existing_chapter_id": existing.id if existing is not None else None,
            "existing_label": existing.label if existing is not None else None,
            "existing_downloaded": bool(existing.downloaded) if existing is not None else None,
            "existing_translated": bool(existing.translated) if existing is not None else None,
            "source_hash": entry["source_hash"],
        }

    has_existing = any(entry["action"] in ("append", "replace") for entry in entries)
    volume_payload = volume_info(session, root_path, volume, series=series)
    if has_existing and not confirm:
        return {
            "dry_run": True,
            "requires_confirmation": True,
            "preview": {
                "volume": volume_payload,
                "chapters": [_entry_preview(entry) for entry in entries],
                "has_existing": True,
                "existing_action": existing_action,
                "translation_mode": translation_mode,
            },
        }

    backup_root = ensure_tmp_dir(root_path) / f"split-{volume.uid or volume.id}-{uuid.uuid4().hex[:8]}"
    backup_root.mkdir(parents=True, exist_ok=True)
    added_files: list[Path] = []
    created_dirs: list[Path] = []
    backups: list[tuple[Path, Path]] = []
    infos: list[dict[str, Any]] = []
    new_ranges: list[dict[str, Any]] = []
    now_iso = _now_iso()
    try:
        for idx, entry in enumerate(entries):
            existing: Chapter | None = entry["existing"]
            action = entry["action"]
            marker = entry["marker"]
            selected = entry["selected"]
            if action == "skip":
                chapter = existing
                tch_info = {}
                try:
                    from scanlate.translator.models import TranslatorChapter

                    tch = session.scalar(
                        select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == chapter.id)
                    )
                    if tch is not None:
                        tch_info = {
                            "translator_chapter_id": int(tch.id),
                            "translator_title_id": int(tch.title_id),
                        }
                except Exception:
                    pass
                infos.append(
                    {
                        "chapter_id": int(chapter.id),
                        "uid": chapter.uid,
                        "number": chapter.number,
                        "label": chapter.label,
                        "pages": 0,
                        "start_page": entry["start_page"],
                        "end_page": entry["end_page"],
                        "action": "skip",
                        "idempotent": True,
                        **tch_info,
                    }
                )
                continue

            if action == "create":
                today = date.today()
                now = utcnow()
                chapter = Chapter(
                    uid=new_uid(),
                    series_id=series.id,
                    number=entry["number_value"],
                    label=entry["db_label"],
                    title=marker["title"],
                    kind=entry["kind"],
                    released=True,
                    released_at=today,
                    first_seen_at=now,
                    downloaded=False,
                    translated=False,
                    published=False,
                    access_status="unknown",
                    raw_status="none",
                    raw_source="manual",
                )
                session.add(chapter)
                session.flush()
                cdir = ensure_chapter_dir(session, root_path, chapter, series=series, create=True)
                created_dirs.append(cdir)
                copied = _copy_split_pages_to_dir(
                    cdir, selected, start_index=1, added_files=added_files
                )
                _mark_split_chapter_source(
                    session,
                    chapter,
                    cdir,
                    volume=volume,
                    copied=copied,
                    mark_downloaded=mark_chapter_downloaded,
                )
                tch_info = {}
                if translation_mode != "none":
                    try:
                        res = connect_chapter_to_translation(
                            session, root_path, chapter.id, mode=translation_mode
                        )
                        tch_info = {
                            "translator_chapter_id": res.get("translator_chapter_id"),
                            "translator_title_id": res.get("translator_title_id"),
                        }
                    except Exception:
                        raise
                if chapter.uid:
                    for op_stage in ("retouch", "upscale"):
                        if volume_ops.get(op_stage):
                            set_stage_state(session, chapter.uid, op_stage, "ready")
                            set_sidecar_operation(cdir, op_stage, True, root=root_path)
                refresh_chapter_sidecar(cdir, root=root_path, session=session, chapter=chapter, series=series)
                info = {
                    "chapter_id": chapter.id,
                    "uid": chapter.uid,
                    "number": chapter.number,
                    "label": chapter.label,
                    "pages": len(copied),
                    "start_page": entry["start_page"],
                    "end_page": entry["end_page"],
                    "action": "create",
                    "idempotent": False,
                    "folder_path": str(cdir),
                    "stages": sorted({item["stage"] for item in copied if item["stage"] != "raw"}),
                    **tch_info,
                }
                infos.append(info)
                new_ranges.append(
                    {
                        "signature": entry["signature"],
                        "chapter_id": int(chapter.id),
                        "start_page": entry["start_page"],
                        "end_page": entry["end_page"],
                        "source_hash": entry["source_hash"],
                        "action": "create",
                        "applied_at": now_iso,
                    }
                )

            elif action == "append":
                chapter = existing
                assert chapter is not None
                from scanlate.library.core import chapter_dir_existing, scan_library

                cdir = chapter_dir_existing(root_path, chapter, scan_library(root_path), session=session)
                if cdir is None:
                    cdir = ensure_chapter_dir(session, root_path, chapter, series=series, create=True)
                    created_dirs.append(cdir)
                copied = _copy_split_pages_to_dir(
                    cdir,
                    selected,
                    start_index=_starting_page_index(cdir),
                    added_files=added_files,
                )
                from scanlate.translator.models import TranslatorChapter

                tch = session.scalar(
                    select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == chapter.id)
                )
                tch_info = {}
                if tch is not None:
                    _append_translator_pages(session, chapter, copied)
                    tch_info = {
                        "translator_chapter_id": int(tch.id),
                        "translator_title_id": int(tch.title_id),
                    }
                elif translation_mode != "none":
                    res = connect_chapter_to_translation(
                        session, root_path, chapter.id, mode=translation_mode
                    )
                    tch_info = {
                        "translator_chapter_id": res.get("translator_chapter_id"),
                        "translator_title_id": res.get("translator_title_id"),
                    }
                if chapter.uid:
                    for op_stage in ("retouch", "upscale"):
                        if volume_ops.get(op_stage):
                            set_stage_state(session, chapter.uid, op_stage, "ready")
                            set_sidecar_operation(cdir, op_stage, True, root=root_path)
                _mark_split_chapter_source(
                    session,
                    chapter,
                    cdir,
                    volume=volume,
                    copied=copied,
                    mark_downloaded=mark_chapter_downloaded,
                )
                refresh_chapter_sidecar(cdir, root=root_path, session=session, chapter=chapter, series=series)
                infos.append(
                    {
                        "chapter_id": chapter.id,
                        "uid": chapter.uid,
                        "number": chapter.number,
                        "label": chapter.label,
                        "pages": len(copied),
                        "start_page": entry["start_page"],
                        "end_page": entry["end_page"],
                        "action": "append",
                        "idempotent": False,
                        "folder_path": str(cdir),
                        "stages": sorted({item["stage"] for item in copied if item["stage"] != "raw"}),
                        **tch_info,
                    }
                )
                new_ranges.append(
                    {
                        "signature": entry["signature"],
                        "chapter_id": int(chapter.id),
                        "start_page": entry["start_page"],
                        "end_page": entry["end_page"],
                        "source_hash": entry["source_hash"],
                        "action": "append",
                        "applied_at": now_iso,
                    }
                )

            else:  # replace
                chapter = existing
                assert chapter is not None
                from scanlate.library.core import chapter_dir_existing, scan_library

                cdir = chapter_dir_existing(root_path, chapter, scan_library(root_path), session=session)
                if cdir is None:
                    cdir = ensure_chapter_dir(session, root_path, chapter, series=series, create=True)
                    created_dirs.append(cdir)
                chapter_backups = _backup_chapter_dirs(cdir, backup_root, f"replace-{idx}")
                backups.extend(chapter_backups)
                # Удаляем старые папки этапов; chapter.json и JSON-скрипты сохраняем.
                for src, _dst in chapter_backups:
                    try:
                        src.resolve().relative_to(cdir.resolve())
                    except ValueError:
                        continue
                    if src.is_dir():
                        shutil.rmtree(src, ignore_errors=True)
                    elif src.exists():
                        try:
                            src.unlink()
                        except OSError:
                            pass
                copied = _copy_split_pages_to_dir(
                    cdir, selected, start_index=1, added_files=added_files
                )
                from scanlate.translator.models import TranslatorChapter

                tch = session.scalar(
                    select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == chapter.id)
                )
                tch_info = {}
                if tch is not None:
                    _replace_translator_pages(session, chapter, cdir)
                    chapter.translated = False
                    chapter.translated_at = None
                    tch_info = {
                        "translator_chapter_id": int(tch.id),
                        "translator_title_id": int(tch.title_id),
                    }
                elif translation_mode != "none":
                    res = connect_chapter_to_translation(
                        session, root_path, chapter.id, mode=translation_mode
                    )
                    tch_info = {
                        "translator_chapter_id": res.get("translator_chapter_id"),
                        "translator_title_id": res.get("translator_title_id"),
                    }
                if marker.get("title"):
                    chapter.title = marker["title"]
                if chapter.uid:
                    for op_stage in ("retouch", "upscale"):
                        if volume_ops.get(op_stage):
                            set_stage_state(session, chapter.uid, op_stage, "ready")
                            set_sidecar_operation(cdir, op_stage, True, root=root_path)
                _mark_split_chapter_source(
                    session,
                    chapter,
                    cdir,
                    volume=volume,
                    copied=copied,
                    mark_downloaded=mark_chapter_downloaded,
                )
                refresh_chapter_sidecar(cdir, root=root_path, session=session, chapter=chapter, series=series)
                infos.append(
                    {
                        "chapter_id": chapter.id,
                        "uid": chapter.uid,
                        "number": chapter.number,
                        "label": chapter.label,
                        "pages": len(copied),
                        "start_page": entry["start_page"],
                        "end_page": entry["end_page"],
                        "action": "replace",
                        "idempotent": False,
                        "folder_path": str(cdir),
                        "stages": sorted({item["stage"] for item in copied if item["stage"] != "raw"}),
                        **tch_info,
                    }
                )
                new_ranges.append(
                    {
                        "signature": entry["signature"],
                        "chapter_id": int(chapter.id),
                        "start_page": entry["start_page"],
                        "end_page": entry["end_page"],
                        "source_hash": entry["source_hash"],
                        "action": "replace",
                        "applied_at": now_iso,
                    }
                )
    except Exception:
        for path in reversed(added_files):
            try:
                if path.exists():
                    path.unlink()
            except OSError:
                pass
        for cdir in reversed(created_dirs):
            shutil.rmtree(cdir, ignore_errors=True)
        _restore_backups(backups)
        shutil.rmtree(backup_root, ignore_errors=True)
        raise

    shutil.rmtree(backup_root, ignore_errors=True)
    # Фиксируем маркеры и историю применённых диапазонов в volume.json.
    side["chapter_markers"] = normalized
    side["split_completed_at"] = now_iso
    side["applied_ranges"] = applied_ranges + new_ranges
    history = side.get("split_chapters")
    history = history if isinstance(history, list) else []
    by_id = {int(item.get("chapter_id")): item for item in history if isinstance(item, dict) and item.get("chapter_id") is not None}
    for info in infos:
        if info.get("action") != "skip":
            by_id[int(info["chapter_id"])] = {
                "chapter_id": info["chapter_id"],
                "number": info.get("number"),
                "label": info.get("label"),
                "pages": info.get("pages", 0),
                "action": info.get("action"),
            }
    side["split_chapters"] = list(by_id.values())
    write_json_atomic(side_path, side, tmp_dir=ensure_tmp_dir(root_path))
    refresh_volume_sidecar(vdir, root=root_path, session=session, volume=volume, series=series)
    return {
        "dry_run": False,
        "idempotent_all": all(item.get("idempotent") for item in infos) if infos else False,
        "applied_ranges": new_ranges,
        "volume": volume_info(session, root_path, volume, series=series),
        "chapters": infos,
    }


def delete_volume_stage(
    session: Session,
    root: str | Path,
    volume_id: int,
    stage: str,
    *,
    dry_run: bool = False,
    to_trash: bool = False,
) -> dict[str, Any]:
    if stage not in VOLUME_STAGES:
        raise LibraryError(f"Неизвестный этап тома: {stage}")
    root_path = Path(root).expanduser().resolve(strict=False)
    volume = session.get(Volume, volume_id)
    if volume is None:
        raise LibraryError("Том не найден")
    series = session.get(Series, volume.series_id)
    if series is None:
        raise LibraryError("Тайтл тома не найден")
    vdir = ensure_volume_dir(session, root_path, volume, series=series, create=False)
    side = read_json(vdir / "volume.json")
    side = side if isinstance(side, dict) else {}
    ops = _sidecar_operations(session, volume.uid, side)
    target = vdir / stage
    if stage in ("retouch", "upscale"):
        applied = bool(ops.get(stage))
        if target.is_dir():
            stats = tree_stats(target)
        else:
            stats = {"exists": False, "files": 0, "bytes": 0}
        warnings = [
            "Файлы уже находятся в raw и не удаляются. Будет сброшена только отметка о выполненной операции."
        ] if not target.is_dir() else [
            "Удаляется старая отдельная папка этапа; отметка операции в raw будет сброшена."
        ]
        preview = {
            "volume_id": volume.id,
            "stage": stage,
            "path": str(target),
            "files": int(stats["files"]),
            "bytes": int(stats["bytes"]),
            "removed": bool(stats["exists"]) or applied,
            "present": bool(applied or target.is_dir()),
            "freed_bytes": int(stats["bytes"]) if dry_run else 0,
            "to_trash": bool(to_trash),
            "warnings": warnings,
        }
        if dry_run:
            return preview
        freed = (
            _delete_path(target, root_path, to_trash=to_trash)
            if target.is_dir()
            else {"exists": False, "files": 0, "bytes": 0, "removed": False, "trashed_path": None}
        )
        set_sidecar_operation(vdir, stage, False, root=root_path)
        if volume.uid:
            delete_stage_state(session, volume.uid, stage)
        refresh_volume_sidecar(vdir, root=root_path, session=session, volume=volume, series=series)
        session.flush()
        return {
            **preview,
            "removed": bool(freed.get("removed") or preview["present"]),
            "files": freed.get("files", 0),
            "bytes": freed.get("bytes", 0),
            "freed_bytes": freed.get("bytes", 0),
            "trashed_path": freed.get("trashed_path"),
        }
    stats = tree_stats(target) if target.exists() else {"exists": False, "files": 0, "bytes": 0}
    preview = {
        "volume_id": volume.id,
        "stage": stage,
        "path": str(target),
        "files": int(stats["files"]),
        "bytes": int(stats["bytes"]),
        "removed": bool(stats["exists"]),
        "present": bool(stats["exists"]),
        "freed_bytes": int(stats["bytes"]) if dry_run else 0,
        "to_trash": bool(to_trash),
        "warnings": [
            "Папка raw будет удалена вместе с отметками о ретуши и апскейле."
        ],
    }
    if dry_run:
        return preview
    freed = _delete_path(target, root_path, to_trash=to_trash)
    for op_stage in ("retouch", "upscale"):
        set_sidecar_operation(vdir, op_stage, False, root=root_path)
    if volume.uid:
        for key in ("raw", "retouch", "upscale"):
            delete_stage_state(session, volume.uid, key)
    refresh_volume_sidecar(vdir, root=root_path, session=session, volume=volume, series=series)
    session.flush()
    return {
        **preview,
        "removed": freed["removed"],
        "files": freed["files"],
        "bytes": freed["bytes"],
        "freed_bytes": freed["bytes"],
        "trashed_path": freed.get("trashed_path"),
    }
