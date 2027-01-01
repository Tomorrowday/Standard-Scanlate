"""Миграция существующих проектов к канонической раскладке папки главы.

Что делает миграция (по умолчанию только dry-run):

* исходные страницы из корня ``translation/`` переносит в ``raw/`` (или
  удаляет побайтово идентичные дубликаты, если канонические этапы уже есть);
* ``translation/clean`` и ``translation/translated`` переносит на уровень
  главы (``<chapter>/clean`` и ``<chapter>/translated``);
* переносит оставшиеся файлы (JSON-скрипты и т.п.) из ``translation/`` в корень
  главы и удаляет саму папку ``translation/``;
* склеенные развороты из legacy-папки ``final/`` переносит в ``translated``;
* обновляет пути ``pages.file_path`` / ``pages.clean_path``,
  ``translator_chapters.folder_path`` и ``chapters.raw_*`` в единой БД;
* пересчитывает ``chapter.json`` (layout/stages/statuses).

Пользовательские правки (тексты в БД, clean/translated, JSON-скрипты) не
удаляются. Различающиеся версии одной страницы не перезаписываются, а
складываются в скрытую папку ``<chapter>/.migration_conflicts/``.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .paths import (
    CANONICAL_SOURCE_STAGES,
    chapter_source_pages,
    list_images,
    natural_key,
)


def _sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _key(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _unique_dest(directory: Path, name: str) -> Path:
    candidate = directory / name
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 2
    while True:
        option = directory / f"{stem} ({counter}){suffix}"
        if not option.exists():
            return option
        counter += 1


def _move_file(src: Path, dst: Path, actions: list[dict[str, Any]], *, kind: str = "move") -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    actions.append({"op": kind, "source": str(src), "dest": str(dst)})


def _move_dir_contents(src_dir: Path, dst_dir: Path, actions: list[dict[str, Any]], conflicts_dir: Path) -> dict[str, Path]:
    """Перенести файлы/папки из legacy-директории в каноническую (с конфликтами)."""
    mapping: dict[str, Path] = {}
    if not src_dir.is_dir():
        return mapping
    dst_dir.mkdir(parents=True, exist_ok=True)
    for child in sorted(src_dir.iterdir(), key=lambda p: natural_key(p.name)):
        target = dst_dir / child.name
        if target.exists():
            if child.is_file() and target.is_file():
                if _sha256(child) == _sha256(target):
                    actions.append({"op": "delete_duplicate", "path": str(child)})
                else:
                    conflict = _unique_dest(conflicts_dir, child.name)
                    _move_file(child, conflict, actions, kind="move_conflict")
                    mapping[_key(child)] = conflict
            else:
                conflict = _unique_dest(conflicts_dir, child.name)
                _move_file(child, conflict, actions, kind="move_conflict")
                mapping[_key(child)] = conflict
        else:
            _move_file(child, target, actions)
            mapping[_key(child)] = target
    actions.append({"op": "remove_empty_dir", "path": str(src_dir)})
    return mapping


def _remap(path: str | None, file_map: dict[str, Path], dir_map: dict[str, Path]) -> str | None:
    if not path:
        return path
    key = _key(path)
    if key in file_map:
        return str(file_map[key])
    for old_dir, new_dir in dir_map.items():
        old_key = _key(old_dir)
        if key == old_key or key.startswith(old_key + os.sep):
            rel = Path(path).relative_to(Path(old_dir))
            return str(new_dir / rel)
    return path


def _chapter_pages_db(conn: sqlite3.Connection, chapter_dir: Path) -> list[dict[str, Any]]:
    """Страницы переводчика, относящиеся к папке главы (по folder_path/file_path)."""
    prefix = _key(chapter_dir)
    rows: list[dict[str, Any]] = []
    seen: set[int] = set()
    for page in conn.execute(
        """
        SELECT p.id, p.chapter_id, p.file_path, p.clean_path, tc.folder_path AS chapter_folder
        FROM pages p
        LEFT JOIN translator_chapters tc ON tc.id = p.chapter_id
        WHERE p.file_path IS NOT NULL
        """
    ).fetchall():
        folder_value = page["chapter_folder"]
        folder_match = bool(folder_value) and (
            _key(folder_value) == prefix or _key(folder_value).startswith(prefix + os.sep)
        )
        file_match = _key(page["file_path"]).startswith(prefix + os.sep)
        if not folder_match and not file_match:
            continue
        pid = int(page["id"])
        if pid in seen:
            continue
        seen.add(pid)
        rows.append(
            {
                "id": pid,
                "chapter_id": int(page["chapter_id"]),
                "file_path": page["file_path"],
                "clean_path": page["clean_path"],
            }
        )
    return rows


def plan_chapter_migration(conn: sqlite3.Connection, root: Path, chapter_dir: Path) -> dict[str, Any]:
    actions: list[dict[str, Any]] = []
    mapping: dict[str, Path] = {}
    dir_map: dict[str, Path] = {}
    conflicts_dir = chapter_dir / ".migration_conflicts"
    warnings: list[str] = []

    trans = chapter_dir / "translation"
    raw_dir = chapter_dir / "raw"
    canonical_stage_files: dict[str, dict[str, Path]] = {}
    for stage in CANONICAL_SOURCE_STAGES:
        files = list_images(chapter_dir / stage)
        if files:
            canonical_stage_files[stage] = {p.name: p for p in files}

    trans_root_files = list_images(trans)
    has_canonical = bool(canonical_stage_files)
    if trans_root_files:
        if not has_canonical:
            # Legacy: все исходники переезжают в raw/.
            for src in trans_root_files:
                dst = raw_dir / src.name
                if dst.exists():
                    if _sha256(src) == _sha256(dst):
                        actions.append({"op": "delete_duplicate", "path": str(src)})
                        mapping[_key(src)] = dst
                    else:
                        conflict = _unique_dest(conflicts_dir / "raw", src.name)
                        _move_file(src, conflict, actions, kind="move_conflict")
                        mapping[_key(src)] = conflict
                else:
                    _move_file(src, dst, actions)
                    mapping[_key(src)] = dst
        else:
            # Канонические этапы уже есть: убираем дубликаты, сохраняем различия.
            stage_hashes: dict[str, dict[str, str | None]] = {}
            for src in trans_root_files:
                src_size = src.stat().st_size if src.exists() else -1
                src_hash: str | None = None
                matched: Path | None = None
                for stage in ("retouch", "upscale", "raw"):
                    candidate = canonical_stage_files.get(stage, {}).get(src.name)
                    if candidate is None:
                        continue
                    try:
                        if candidate.stat().st_size != src_size:
                            continue
                    except OSError:
                        continue
                    if src_hash is None:
                        src_hash = _sha256(src)
                    if stage not in stage_hashes:
                        stage_hashes[stage] = {}
                    if src.name not in stage_hashes[stage]:
                        stage_hashes[stage][src.name] = _sha256(candidate)
                    if stage_hashes[stage].get(src.name) == src_hash:
                        matched = candidate
                        break
                if matched is not None:
                    actions.append({"op": "delete_duplicate", "path": str(src)})
                    mapping[_key(src)] = matched
                    continue
                same_name: list[Path] = [
                    canonical_stage_files[stage][src.name]
                    for stage in ("retouch", "upscale", "raw")
                    if src.name in canonical_stage_files.get(stage, {})
                ]
                if same_name:
                    conflict = _unique_dest(conflicts_dir / "translation_root", src.name)
                    _move_file(src, conflict, actions, kind="move_conflict")
                    mapping[_key(src)] = same_name[0]
                    warnings.append(
                        f"{src.name}: версия в translation/ отличается от канонического этапа; "
                        f"сохранена в {conflict}"
                    )
                else:
                    dst = _unique_dest(raw_dir, src.name)
                    _move_file(src, dst, actions)
                    mapping[_key(src)] = dst
                    warnings.append(f"{src.name}: страница из translation/ перенесена в raw/")

    # clean/translated: legacy translation/<kind> -> <chapter>/<kind>.
    for kind in ("clean", "translated"):
        legacy = trans / kind
        canonical = chapter_dir / kind
        if legacy.is_dir() and not canonical.exists():
            actions.append({"op": "move_dir", "source": str(legacy), "dest": str(canonical)})
            dir_map[_key(legacy)] = canonical
            file_map = {_key(p): canonical / p.name for p in list_images(legacy)}
            mapping.update(file_map)
        elif legacy.is_dir() and canonical.is_dir():
            file_map = _move_dir_contents(legacy, canonical, actions, conflicts_dir / kind)
            mapping.update(file_map)
            dir_map[_key(legacy)] = canonical
            for child in list(legacy.rglob("*")) if legacy.is_dir() else []:
                if child.is_file():
                    rel = child.relative_to(legacy)
                    mapping.setdefault(_key(child), canonical / rel)

    # legacy final -> translated (развороты — это заменённые страницы перевода).
    final_dir = chapter_dir / "final"
    if final_dir.is_dir() and list_images(final_dir):
        translated_dir = chapter_dir / "translated"
        for src in list_images(final_dir):
            dst = translated_dir / src.name
            if dst.exists():
                if _sha256(src) == _sha256(dst):
                    actions.append({"op": "delete_duplicate", "path": str(src)})
                else:
                    dst = _unique_dest(translated_dir, src.name)
                    _move_file(src, dst, actions)
            else:
                _move_file(src, dst, actions)
            mapping[_key(src)] = dst
    if final_dir.is_dir():
        actions.append({"op": "remove_empty_dir", "path": str(final_dir)})

    if (trans / "clean").is_dir() and not any((trans / "clean").iterdir()):
        actions.append({"op": "remove_empty_dir", "path": str(trans / "clean")})
    if (trans / "translated").is_dir() and not any((trans / "translated").iterdir()):
        actions.append({"op": "remove_empty_dir", "path": str(trans / "translated")})

    # Оставшееся содержимое translation/ (JSON/TXT-скрипты и прочее) переносим
    # в корень главы, после чего legacy-папку translation/ удаляем.
    if trans.is_dir():
        handled_names = {src.name for src in trans_root_files}
        for child in sorted(trans.iterdir(), key=lambda item: natural_key(item.name)):
            if child.name.casefold() in ("clean", "translated"):
                continue
            if child.name in handled_names:
                continue
            target = chapter_dir / child.name
            if child.is_file():
                if target.exists():
                    if _sha256(child) == _sha256(target):
                        actions.append({"op": "delete_duplicate", "path": str(child)})
                    else:
                        conflict = _unique_dest(conflicts_dir / "translation_extra", child.name)
                        _move_file(child, conflict, actions, kind="move_conflict")
                        mapping[_key(child)] = conflict
                        warnings.append(
                            f"{child.name}: файл из translation/ отличается от файла в корне главы; "
                            f"сохранён в {conflict}"
                        )
                else:
                    _move_file(child, target, actions)
                    mapping[_key(child)] = target
            elif child.is_dir():
                if target.exists():
                    conflict = _unique_dest(conflicts_dir / "translation_extra", child.name)
                    _move_file(child, conflict, actions, kind="move_conflict")
                    mapping[_key(child)] = conflict
                else:
                    actions.append({"op": "move_dir", "source": str(child), "dest": str(target)})
                    mapping[_key(child)] = target
        actions.append({"op": "remove_empty_dir", "path": str(trans)})

    # Обновления путей страниц в БД.
    page_updates: list[dict[str, Any]] = []
    for page in _chapter_pages_db(conn, chapter_dir):
        new_file = _remap(page["file_path"], mapping, dir_map)
        new_clean = _remap(page["clean_path"], mapping, dir_map)
        # Если clean_path после переноса указывает на несуществующий файл, но
        # страница осталась — оставляем как есть (integrity покажет проблему).
        if new_file != page["file_path"] or new_clean != page["clean_path"]:
            page_updates.append(
                {
                    "id": page["id"],
                    "old_file_path": page["file_path"],
                    "file_path": new_file,
                    "old_clean_path": page["clean_path"],
                    "clean_path": new_clean,
                }
            )

    # Обновление tracker-главы (raw_path/raw_status/raw_pages).
    chapter_update: dict[str, Any] | None = None
    raw_files_after = list_images(raw_dir)
    if not raw_files_after and trans_root_files and not has_canonical:
        raw_files_after = trans_root_files
    if raw_dir.is_dir() and list_images(raw_dir) or raw_files_after:
        sidecar_path = chapter_dir / "chapter.json"
        sidecar: dict[str, Any] = {}
        if sidecar_path.is_file():
            try:
                sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                sidecar = {}
        chapter_id = sidecar.get("tracker_chapter_id")
        source_stage, source_dir, source_files = chapter_source_pages(chapter_dir)
        row = None
        if chapter_id is not None:
            row = conn.execute("SELECT id, raw_path, raw_status, raw_pages FROM chapters WHERE id = ?", (int(chapter_id),)).fetchone()
        if row is None:
            # Ищем по translator_chapters canonical_chapter_id.
            tr = conn.execute(
                "SELECT canonical_chapter_id FROM translator_chapters WHERE folder_path LIKE ?",
                (str(trans) + "%",),
            ).fetchone()
            if tr and tr["canonical_chapter_id"] is not None:
                row = conn.execute(
                    "SELECT id, raw_path, raw_status, raw_pages FROM chapters WHERE id = ?",
                    (int(tr["canonical_chapter_id"]),),
                ).fetchone()
        if row is not None:
            raw_pages = len(raw_files_after)
            desired_raw_path = str(raw_dir)
            if (
                row["raw_path"] != desired_raw_path
                or row["raw_status"] != "ready"
                or row["raw_pages"] != raw_pages
            ):
                chapter_update = {
                    "id": int(row["id"]),
                    "raw_path": desired_raw_path,
                    "raw_status": "ready",
                    "raw_pages": raw_pages,
                }

    # Папка главы переводчика: .../<глава>/translation -> .../<глава>.
    translator_folder_updates: list[dict[str, Any]] = []
    try:
        rows = conn.execute(
            "SELECT id, folder_path FROM translator_chapters WHERE folder_path IS NOT NULL"
        ).fetchall()
    except sqlite3.OperationalError:
        rows = []
    trans_key = _key(trans)
    for row in rows:
        value = row["folder_path"]
        if not value:
            continue
        value_key = _key(value)
        if value_key == trans_key or value_key.startswith(trans_key + os.sep):
            translator_folder_updates.append(
                {
                    "id": int(row["id"]),
                    "old_folder_path": value,
                    "folder_path": str(chapter_dir),
                }
            )

    return {
        "chapter_dir": str(chapter_dir),
        "actions": actions,
        "page_updates": page_updates,
        "chapter_update": chapter_update,
        "translator_folder_updates": translator_folder_updates,
        "warnings": warnings,
    }


def _apply_actions(actions: list[dict[str, Any]], *, apply: bool) -> None:
    for action in actions:
        op = action["op"]
        if op in ("move", "move_conflict"):
            src = Path(action["source"])
            dst = Path(action["dest"])
            if apply and src.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                os.replace(src, dst)
        elif op == "move_dir":
            src = Path(action["source"])
            dst = Path(action["dest"])
            if apply and src.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.replace(src, dst)
                except OSError:
                    shutil.move(str(src), str(dst))
        elif op == "delete_duplicate":
            src = Path(action["path"])
            if apply and src.exists():
                try:
                    os.unlink(src)
                except OSError:
                    pass
        elif op == "remove_empty_dir":
            path = Path(action["path"])
            if apply and path.is_dir():
                try:
                    path.rmdir()
                except OSError:
                    pass


def migrate_structure(
    db_file: str | Path,
    root: str | Path,
    *,
    apply: bool = False,
) -> dict[str, Any]:
    """План/применение миграции всех глав библиотеки к канонической раскладке."""
    db_path = Path(db_file).resolve()
    root_path = Path(root).expanduser().resolve()
    series_root = root_path / "series"
    if not db_path.is_file():
        raise FileNotFoundError(f"БД не найдена: {db_path}")
    if not series_root.is_dir():
        return {"apply": bool(apply), "chapters": [], "summary": {"chapters": 0}}

    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=15000")
        chapter_dirs: list[Path] = []
        for series_dir in sorted(series_root.iterdir(), key=lambda p: natural_key(p.name)):
            chapters_dir = series_dir / "chapters"
            if not chapters_dir.is_dir():
                continue
            for cdir in sorted((p for p in chapters_dir.iterdir() if p.is_dir()), key=lambda p: natural_key(p.name)):
                chapter_dirs.append(cdir)
        plans = [plan_chapter_migration(conn, root_path, cdir) for cdir in chapter_dirs]
        totals = {
            "chapters": len(plans),
            "chapters_changed": sum(
                1
                for p in plans
                if p["actions"]
                or p["page_updates"]
                or p["chapter_update"]
                or p.get("translator_folder_updates")
            ),
            "moves": sum(1 for p in plans for a in p["actions"] if a["op"] in ("move", "move_conflict", "move_dir")),
            "duplicates_removed": sum(1 for p in plans for a in p["actions"] if a["op"] == "delete_duplicate"),
            "page_updates": sum(len(p["page_updates"]) for p in plans),
            "chapter_updates": sum(1 for p in plans if p["chapter_update"]),
            "translator_folder_updates": sum(len(p.get("translator_folder_updates") or []) for p in plans),
            "warnings": sum(len(p["warnings"]) for p in plans),
        }
        backup_dir: Path | None = None
        if apply and totals["chapters_changed"] > 0:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            backup_dir = db_path.parent / "backups" / f"structure-{stamp}"
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup_conn = sqlite3.connect(str(backup_dir / db_path.name))
            try:
                conn.backup(backup_conn)
            finally:
                backup_conn.close()
            (backup_dir / "manifest.json").write_text(
                json.dumps({"root": str(root_path), "plans": plans}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            # Каждую главу применяем отдельной короткой транзакцией, чтобы
            # не держать блокировку записи SQLite на всю миграцию библиотеки.
            for plan in plans:
                has_updates = bool(
                    plan["actions"]
                    or plan["page_updates"]
                    or plan["chapter_update"]
                    or plan.get("translator_folder_updates")
                )
                if not has_updates:
                    continue
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    for action in plan["actions"]:
                        _apply_actions([action], apply=True)
                    for update in plan["page_updates"]:
                        conn.execute(
                            "UPDATE pages SET file_path = ?, clean_path = ? WHERE id = ?",
                            (update["file_path"], update["clean_path"], update["id"]),
                        )
                    if plan["chapter_update"]:
                        cu = plan["chapter_update"]
                        conn.execute(
                            "UPDATE chapters SET raw_path = ?, raw_status = ?, raw_pages = ? WHERE id = ?",
                            (cu["raw_path"], cu["raw_status"], cu["raw_pages"], cu["id"]),
                        )
                    for upd in plan.get("translator_folder_updates") or []:
                        conn.execute(
                            "UPDATE translator_chapters SET folder_path = ? WHERE id = ?",
                            (upd["folder_path"], upd["id"]),
                        )
                    conn.execute("COMMIT")
                except Exception:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise
            # Обновляем sidecar-файлы после успешных переносов.
            from .core import refresh_chapter_sidecar_file

            for plan in plans:
                cdir = Path(plan["chapter_dir"])
                if cdir.is_dir():
                    refresh_chapter_sidecar_file(cdir, root_path)
        return {
            "apply": bool(apply),
            "backup_dir": str(backup_dir) if backup_dir else None,
            "summary": totals,
            "chapters": plans,
        }
    finally:
        conn.close()


__all__ = ["migrate_structure", "plan_chapter_migration"]
