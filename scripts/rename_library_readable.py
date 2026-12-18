#!/usr/bin/env python3
"""Переименование папок библиотеки в читаемые названия (без смены структуры этапов).

Меняет только имена папок серий и глав:
  <library>/series/<старое имя>/chapters/<старое имя>/
    -> <library>/series/<Читаемое название>/chapters/<Глава 001 | Спецглава — ...>/

Обновляет пути в manga_db.sqlite, tracker.db (raw_path) и slug в sidecar-файлах.
Поддерживает --dry-run (по умолчанию), --apply и --rollback <backup_dir>.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

# Импортируем общие утилиты миграции (тот же каталог scripts/)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import migrate_library as ml  # noqa: E402


DEFAULT_TRACKER_DB = ml.DEFAULT_TRACKER_DB
DEFAULT_TRANSLATOR_DB = ml.DEFAULT_TRANSLATOR_DB
DEFAULT_BACKUP_BASE = ml.DEFAULT_BACKUP_BASE
FORBIDDEN_CHARS = set('<>:"/\\|?*')
RESERVED_WINDOWS = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sanitize_name(text: str, max_len: int = 90) -> str:
    s = str(text or "")
    s = "".join(" " if (ord(ch) < 32 or ch in FORBIDDEN_CHARS) else ch for ch in s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.rstrip(" .")
    if not s:
        s = "Без названия"
    if s.upper() in RESERVED_WINDOWS:
        s = s + "_"
    if len(s) > max_len:
        s = s[:max_len].rstrip(" .")
    return s


def decimal_str(value: Any) -> str | None:
    if value is None:
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        return None
    if d == 0:
        return "0"
    return format(d.normalize(), "f")


def readable_chapter_name(number: Any, kind: str | None, label: str | None, fallback: str | None) -> str:
    if number is not None:
        ds = decimal_str(number)
        if ds is not None:
            if "." in ds:
                int_part, frac = ds.split(".", 1)
                try:
                    int_fmt = f"{int(int_part):03d}"
                except ValueError:
                    int_fmt = int_part
                return sanitize_name(f"Глава {int_fmt}.{frac}")
            try:
                return sanitize_name(f"Глава {int(Decimal(ds)):03d}")
            except (ValueError, InvalidOperation):
                return sanitize_name(f"Глава {ds}")
    suffix = sanitize_name(label or fallback or "", max_len=70)
    if suffix and suffix != "Без названия":
        return sanitize_name(f"Спецглава — {suffix}", max_len=90)
    return "Спецглава"


def load_data(translator_db: Path, tracker_db: Path) -> dict[str, Any]:
    tr = ml.connect_ro(translator_db)
    try:
        tcols = set(ml.table_columns(tr, "titles"))
        ccols = set(ml.table_columns(tr, "chapters"))
        if "uid" not in tcols or "uid" not in ccols:
            raise ml.MigrationError("В БД переводчика нет uid — сначала выполните migrate_library.py --apply")
        titles = [dict(r) for r in tr.execute(
            "SELECT id, uid, name, folder_path FROM titles ORDER BY id"
        )]
        chapters = [dict(r) for r in tr.execute(
            "SELECT id, uid, title_id, chapter_number, folder_path FROM chapters ORDER BY id"
        )]
        pages = [dict(r) for r in tr.execute(
            "SELECT id, chapter_id, file_path, clean_path FROM pages ORDER BY id"
        )]
    finally:
        tr.close()

    tk = ml.connect_ro(tracker_db)
    try:
        series = [dict(r) for r in tk.execute("SELECT * FROM series ORDER BY id")]
        tracker_chapters = [dict(r) for r in tk.execute("SELECT * FROM chapters ORDER BY id")]
        series_links = [dict(r) for r in tk.execute("SELECT * FROM series_links ORDER BY series_uid")]
        chapter_links = [dict(r) for r in tk.execute("SELECT * FROM chapter_links ORDER BY chapter_uid")]
    finally:
        tk.close()

    return {
        "titles": titles,
        "chapters": chapters,
        "pages": pages,
        "series": series,
        "tracker_chapters": tracker_chapters,
        "series_links": series_links,
        "chapter_links": chapter_links,
    }


def build_plan(args: argparse.Namespace, backup_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    library_root = Path(os.path.abspath(str(args.library_root)))
    translator_db = Path(args.translator_db).resolve()
    tracker_db = Path(args.tracker_db).resolve()
    data = load_data(translator_db, tracker_db)

    titles = {t["id"]: t for t in data["titles"]}
    tracker_series = {s["id"]: s for s in data["series"]}
    tracker_chapters = {c["id"]: c for c in data["tracker_chapters"]}

    title_series_link = {int(l["translator_title_id"]): int(l["tracker_series_id"]) for l in data["series_links"]}
    chapter_link_by_tcid = {int(l["translator_chapter_id"]): l for l in data["chapter_links"]}
    title_by_series_id = {int(l["tracker_series_id"]): int(l["translator_title_id"]) for l in data["series_links"]}
    linked_tracker_chapter_ids = {int(l["tracker_chapter_id"]) for l in data["chapter_links"]}
    linked_translator_chapter_ids = {int(l["translator_chapter_id"]) for l in data["chapter_links"]}

    conflicts: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    # --- читаемые названия серий ------------------------------------------
    series_entries: list[dict[str, Any]] = []
    used_series_names: set[str] = set()
    series_entry_by_tid: dict[int, dict[str, Any]] = {}

    for t in sorted(data["titles"], key=lambda x: x["id"]):
        tid = int(t["id"])
        sid = title_series_link.get(tid)
        ts = tracker_series.get(sid) if sid is not None else None
        preferred = ""
        if ts:
            preferred = (ts.get("title_ru") or "").strip()
        if not preferred:
            preferred = (t.get("name") or "").strip()
        if not preferred and ts:
            preferred = (ts.get("title_original") or "").strip()
        name = sanitize_name(preferred or f"Серия {tid}", max_len=80)
        base_name = name
        counter = 2
        while ml.norm_key(library_root / "series" / name) in used_series_names:
            name = sanitize_name(f"{base_name} ({counter})", max_len=84)
            counter += 1
        used_series_names.add(ml.norm_key(library_root / "series" / name))
        old_series_dir = Path(os.path.abspath(t["folder_path"]))
        new_series_dir = library_root / "series" / name
        entry = {
            "translator_title_id": tid,
            "tracker_series_id": sid,
            "series_uid": t["uid"],
            "source_title": preferred,
            "new_name": name,
            "old_folder": str(old_series_dir),
            "new_folder": str(new_series_dir),
        }
        series_entries.append(entry)
        series_entry_by_tid[tid] = entry

    # --- главы переводчика -------------------------------------------------
    chapter_entries: list[dict[str, Any]] = []
    chapter_entry_by_old_dir: dict[str, dict[str, Any]] = {}
    used_chapter_names: dict[int, set[str]] = {}

    def alloc_chapter_name(tid: int, proposed: str) -> str:
        used = used_chapter_names.setdefault(tid, set())
        name = proposed
        base = proposed
        counter = 2
        while name.lower() in used:
            name = sanitize_name(f"{base} ({counter})", max_len=96)
            counter += 1
        used.add(name.lower())
        return name

    translator_chapters_by_tid: dict[int, list[dict[str, Any]]] = {}
    for ch in sorted(data["chapters"], key=lambda x: (x["title_id"], x["id"])):
        translator_chapters_by_tid.setdefault(int(ch["title_id"]), []).append(ch)

    for tid in sorted(translator_chapters_by_tid):
        se = series_entry_by_tid.get(tid)
        if se is None:
            conflicts.append({"type": "chapter_without_series", "translator_title_id": tid})
            continue
        old_series_dir = Path(se["old_folder"])
        new_series_dir = Path(se["new_folder"])
        for ch in translator_chapters_by_tid[tid]:
            tcid = int(ch["id"])
            link = chapter_link_by_tcid.get(tcid)
            tc = tracker_chapters.get(int(link["tracker_chapter_id"])) if link else None
            if tc is not None:
                proposed = readable_chapter_name(
                    tc.get("number"), tc.get("kind"), tc.get("label"), ch.get("chapter_number")
                )
            else:
                proposed = readable_chapter_name(None, "special", ch.get("chapter_number"), None)
            ch_name = alloc_chapter_name(tid, proposed)
            old_translation_dir = Path(os.path.abspath(ch["folder_path"]))
            old_ch_dir = old_translation_dir.parent
            if ml.norm_key(old_ch_dir.parent) != ml.norm_key(old_series_dir / "chapters"):
                conflicts.append({
                    "type": "unexpected_chapter_layout",
                    "translator_chapter_id": tcid,
                    "chapter_dir": str(old_ch_dir),
                    "expected_parent": str(old_series_dir / "chapters"),
                })
            fs_new_ch_dir = old_series_dir / "chapters" / ch_name
            final_new_ch_dir = new_series_dir / "chapters" / ch_name
            entry = {
                "kind": "translation_chapter",
                "chapter_uid": ch["uid"],
                "translator_chapter_id": tcid,
                "tracker_chapter_id": int(tc["id"]) if tc else None,
                "translator_title_id": tid,
                "new_name": ch_name,
                "old_chapter_dir": str(old_ch_dir),
                "new_chapter_dir": str(final_new_ch_dir),
                "old_translation_dir": str(old_translation_dir),
                "new_translation_dir": str(final_new_ch_dir / "translation"),
                "fs_rename_old": str(old_ch_dir),
                "fs_rename_new": str(fs_new_ch_dir),
                "has_translation": True,
            }
            chapter_entries.append(entry)
            chapter_entry_by_old_dir[ml.norm_key(old_ch_dir)] = entry

    # --- главы трекера без переводчика, но с raw в библиотеке -------------
    for tc in sorted(data["tracker_chapters"], key=lambda x: x["id"]):
        tcid = int(tc["id"])
        if tcid in linked_tracker_chapter_ids:
            continue
        raw_path = tc.get("raw_path")
        if not raw_path:
            continue
        raw_path_obj = Path(os.path.abspath(raw_path))
        if not ml.is_within(raw_path_obj, library_root):
            warnings.append({
                "type": "tracker_raw_outside_library",
                "tracker_chapter_id": tcid, "raw_path": raw_path,
            })
            continue
        old_ch_dir = raw_path_obj.parent
        if ml.norm_key(old_ch_dir) in chapter_entry_by_old_dir:
            continue
        sid = int(tc["series_id"])
        tid = title_by_series_id.get(sid)
        se = series_entry_by_tid.get(tid) if tid is not None else None
        if se is None:
            conflicts.append({
                "type": "raw_chapter_without_series",
                "tracker_chapter_id": tcid, "series_id": sid,
            })
            continue
        old_series_dir = Path(se["old_folder"])
        new_series_dir = Path(se["new_folder"])
        proposed = readable_chapter_name(tc.get("number"), tc.get("kind"), tc.get("label"), None)
        ch_name = alloc_chapter_name(int(tid), proposed)
        fs_new_ch_dir = old_series_dir / "chapters" / ch_name
        final_new_ch_dir = new_series_dir / "chapters" / ch_name
        entry = {
            "kind": "raw_only_chapter",
            "chapter_uid": tc.get("uid"),
            "translator_chapter_id": None,
            "tracker_chapter_id": tcid,
            "translator_title_id": int(tid),
            "new_name": ch_name,
            "old_chapter_dir": str(old_ch_dir),
            "new_chapter_dir": str(final_new_ch_dir),
            "old_translation_dir": None,
            "new_translation_dir": None,
            "old_raw_dir": str(raw_path_obj),
            "new_raw_dir": str(final_new_ch_dir / "raw"),
            "fs_rename_old": str(old_ch_dir),
            "fs_rename_new": str(fs_new_ch_dir),
            "has_translation": False,
        }
        chapter_entries.append(entry)
        chapter_entry_by_old_dir[ml.norm_key(old_ch_dir)] = entry

    # --- проверка коллизий на диске ---------------------------------------
    used_chapter_old_dirs: set[str] = set()
    for ce in chapter_entries:
        old_dir = ce["old_chapter_dir"]
        if ml.norm_key(old_dir) in used_chapter_old_dirs:
            conflicts.append({"type": "duplicate_old_chapter_dir", "path": old_dir})
        used_chapter_old_dirs.add(ml.norm_key(old_dir))
        if not ml.p_isdir(old_dir):
            conflicts.append({"type": "old_chapter_dir_missing", "path": old_dir})
    # Проверяем уже после всех: целевое имя главы не должно существовать
    for ce in chapter_entries:
        new_fs = ce["fs_rename_new"]
        if ml.norm_key(new_fs) == ml.norm_key(ce["old_chapter_dir"]):
            continue
        if ml.p_exists(new_fs):
            conflicts.append({
                "type": "chapter_target_exists",
                "old": ce["old_chapter_dir"], "new": new_fs,
            })
    for se in series_entries:
        if not ml.p_isdir(se["old_folder"]):
            conflicts.append({"type": "old_series_dir_missing", "path": se["old_folder"]})
        if ml.norm_key(se["new_folder"]) == ml.norm_key(se["old_folder"]):
            continue
        if ml.p_exists(se["new_folder"]):
            conflicts.append({
                "type": "series_target_exists",
                "old": se["old_folder"], "new": se["new_folder"],
            })
    # Предварительная проверка итоговых путей (после переименования серии)
    final_targets = [ce["new_chapter_dir"] for ce in chapter_entries] + [se["new_folder"] for se in series_entries]
    seen_final: dict[str, str] = {}
    for p in final_targets:
        nk = ml.norm_key(p)
        if nk in seen_final:
            conflicts.append({"type": "final_path_collision", "path": p, "other": seen_final[nk]})
        seen_final[nk] = p

    # --- обновления БД -----------------------------------------------------
    title_updates = []
    for se in series_entries:
        title_updates.append({
            "id": se["translator_title_id"],
            "old_folder_path": se["old_folder"],
            "new_folder_path": se["new_folder"],
        })
    chapter_updates = []
    for ce in chapter_entries:
        if ce["kind"] != "translation_chapter":
            continue
        chapter_updates.append({
            "id": ce["translator_chapter_id"],
            "old_folder_path": ce["old_translation_dir"],
            "new_folder_path": ce["new_translation_dir"],
        })
    page_updates = []
    expected_missing: list[dict[str, Any]] = []
    missing_before = 0
    for page in data["pages"]:
        tcid = int(page["chapter_id"])
        link = chapter_link_by_tcid.get(tcid)
        if link is None:
            # возможно, страница у главы без связи — ищем по главе переводчика
            ch = next((c for c in data["chapters"] if int(c["id"]) == tcid), None)
            if ch is None:
                continue
            old_tr_dir = Path(os.path.abspath(ch["folder_path"]))
            ce = chapter_entry_by_old_dir.get(ml.norm_key(old_tr_dir.parent))
        else:
            ch = next((c for c in data["chapters"] if int(c["id"]) == tcid), None)
            old_tr_dir = Path(os.path.abspath(ch["folder_path"])) if ch else None
            ce = chapter_entry_by_old_dir.get(ml.norm_key(old_tr_dir.parent)) if old_tr_dir else None
        if ce is None:
            conflicts.append({"type": "page_without_chapter_entry", "page_id": page["id"], "chapter_id": tcid})
            continue
        old_ch_dir = Path(ce["old_chapter_dir"])
        new_ch_dir = Path(ce["new_chapter_dir"])
        pu = {
            "page_id": page["id"],
            "chapter_id": tcid,
            "chapter_uid": ce["chapter_uid"],
            "file_path_old": page["file_path"],
            "file_path_new": None,
            "clean_path_old": page["clean_path"],
            "clean_path_new": None,
        }
        for field in ("file_path", "clean_path"):
            old_val = page[field]
            if old_val is None:
                continue
            if not ml.is_within(old_val, old_ch_dir) or ml.norm_key(old_val) == ml.norm_key(old_ch_dir):
                conflicts.append({
                    "type": "page_path_outside_chapter_dir",
                    "page_id": page["id"], "field": field,
                    "path": old_val, "chapter_dir": str(old_ch_dir),
                })
                continue
            rel = ml.path_rel(old_val, old_ch_dir)
            new_val = os.path.abspath(os.path.join(str(new_ch_dir), rel))
            pu[f"{field}_new"] = new_val
            if not ml.p_exists(old_val):
                missing_before += 1
                expected_missing.append({
                    "page_id": page["id"], "chapter_id": tcid, "field": field,
                    "old_path": old_val, "new_path": new_val,
                })
        page_updates.append(pu)

    tracker_raw_updates = []
    for tc in sorted(data["tracker_chapters"], key=lambda x: x["id"]):
        rp = tc.get("raw_path")
        if not rp:
            continue
        rp_obj = Path(os.path.abspath(rp))
        old_ch_dir = rp_obj.parent
        ce = chapter_entry_by_old_dir.get(ml.norm_key(old_ch_dir))
        if ce is None:
            conflicts.append({
                "type": "raw_path_without_chapter_entry",
                "tracker_chapter_id": tc["id"], "raw_path": rp,
            })
            continue
        rel = ml.path_rel(rp, old_ch_dir)
        new_rp = os.path.abspath(os.path.join(ce["new_chapter_dir"], rel))
        tracker_raw_updates.append({
            "tracker_chapter_id": tc["id"],
            "old_raw_path": rp,
            "new_raw_path": new_rp,
        })

    # --- sidecar slug ------------------------------------------------------
    sidecar_updates = []
    for se in series_entries:
        old_path = os.path.join(se["old_folder"], "series.json")
        new_path = os.path.join(se["new_folder"], "series.json")
        old_obj = None
        if ml.p_isfile(old_path):
            try:
                old_obj = ml.read_json(old_path)
            except Exception as exc:
                conflicts.append({"type": "malformed_sidecar", "path": old_path, "error": str(exc)})
        sidecar_updates.append({
            "kind": "series",
            "uid": se["series_uid"],
            "old_path": old_path,
            "new_path": new_path,
            "old_slug": (old_obj or {}).get("slug") if isinstance(old_obj, dict) else None,
            "new_slug": se["new_name"],
        })
    for ce in chapter_entries:
        old_path = os.path.join(ce["old_chapter_dir"], "chapter.json")
        new_path = os.path.join(ce["new_chapter_dir"], "chapter.json")
        old_obj = None
        if ml.p_isfile(old_path):
            try:
                old_obj = ml.read_json(old_path)
            except Exception as exc:
                conflicts.append({"type": "malformed_sidecar", "path": old_path, "error": str(exc)})
        sidecar_updates.append({
            "kind": "chapter",
            "uid": ce["chapter_uid"],
            "old_path": old_path,
            "new_path": new_path,
            "old_slug": (old_obj or {}).get("slug") if isinstance(old_obj, dict) else None,
            "new_slug": ce["new_name"],
        })

    # --- инвентарь до -----------------------------------------------------
    library_files = ml.scan_tree(library_root)
    sidecar_old_norms = {ml.norm_key(s["old_path"]) for s in sidecar_updates}
    non_sidecar_files = [f for f in library_files if ml.norm_key(f["abs"]) not in sidecar_old_norms]
    inventory_before = {
        "all_files": len(library_files),
        "non_sidecar_files": len(non_sidecar_files),
        "non_sidecar_bytes": sum(f["size"] for f in non_sidecar_files),
    }

    # Проверка длины путей (предупреждение)
    long_paths = []
    for p in final_targets:
        if len(p) > 240:
            long_paths.append(p)
    if long_paths:
        warnings.append({"type": "long_target_paths", "count": len(long_paths), "examples": long_paths[:5]})

    plan = {
        "schema_version": 1,
        "operation": "rename_readable",
        "generated_at": now_iso(),
        "mode": "apply" if args.apply else "dry-run",
        "library_root": str(library_root),
        "tracker_db": str(tracker_db),
        "translator_db": str(translator_db),
        "backup_dir": str(backup_dir),
        "inventory_before": inventory_before,
        "series": series_entries,
        "chapters": chapter_entries,
        "translator_title_updates": title_updates,
        "translator_chapter_updates": chapter_updates,
        "page_updates": page_updates,
        "tracker_raw_updates": tracker_raw_updates,
        "sidecar_updates": sidecar_updates,
        "expected_missing": expected_missing,
        "missing_before": missing_before,
        "conflicts": conflicts,
        "warnings": warnings,
    }
    audit = {
        "generated_at": now_iso(),
        "library_root": str(library_root),
        "inventory_before": inventory_before,
        "series": series_entries,
        "chapters": chapter_entries,
        "missing_before": missing_before,
        "expected_missing": expected_missing,
        "conflicts": conflicts,
        "warnings": warnings,
    }
    return json.loads(json.dumps(plan, ensure_ascii=False, default=str)), json.loads(json.dumps(audit, ensure_ascii=False, default=str))


def render_report(plan: dict[str, Any], verification: dict[str, Any] | None = None) -> str:
    lines: list[str] = []
    mode = "APPLY" if plan.get("mode") == "apply" else "DRY-RUN"
    lines.append("=" * 78)
    lines.append(f"ПЕРЕИМЕНОВАНИЕ БИБЛИОТЕКИ В ЧИТАЕМЫЕ НАЗВАНИЯ — {mode}")
    lines.append("=" * 78)
    lines.append(f"Время: {plan['generated_at']}")
    lines.append(f"Библиотека: {plan['library_root']}")
    lines.append(f"Бэкап/отчёт: {plan['backup_dir']}")
    lines.append("")
    lines.append("--- Серии ---")
    for se in plan["series"]:
        lines.append(f"  {Path(se['old_folder']).name}")
        lines.append(f"    -> {se['new_name']}")
    lines.append("")
    lines.append("--- Главы ---")
    by_series: dict[int, list[dict[str, Any]]] = {}
    for ce in plan["chapters"]:
        by_series.setdefault(int(ce["translator_title_id"]), []).append(ce)
    for tid in sorted(by_series):
        lines.append(f"  Серия T{tid}: {len(by_series[tid])} глав")
        for ce in sorted(by_series[tid], key=lambda x: x["new_name"]):
            lines.append(f"    {Path(ce['old_chapter_dir']).name} -> {ce['new_name']}")
    lines.append("")
    if plan.get("conflicts"):
        lines.append("--- КОНФЛИКТЫ ---")
        for c in plan["conflicts"]:
            lines.append("  " + json.dumps(c, ensure_ascii=False))
        lines.append("")
    if plan.get("warnings"):
        lines.append("--- Предупреждения ---")
        for w in plan["warnings"]:
            lines.append("  " + json.dumps(w, ensure_ascii=False))
        lines.append("")
    inv = plan.get("inventory_before", {})
    lines.append(
        f"Инвентарь до: всего файлов={inv.get('all_files')}, "
        f"без sidecar={inv.get('non_sidecar_files')}, байт={inv.get('non_sidecar_bytes')}"
    )
    lines.append(f"Обновлений в БД переводчика: titles={len(plan['translator_title_updates'])}, "
                 f"chapters={len(plan['translator_chapter_updates'])}, pages={len(plan['page_updates'])}")
    lines.append(f"Обновлений raw_path трекера: {len(plan['tracker_raw_updates'])}")
    lines.append(f"Sidecar к обновлению slug: {len(plan['sidecar_updates'])}")
    lines.append(f"Отсутствующих файлов до переименования: {plan.get('missing_before', 0)}")
    lines.append("")
    if verification is not None:
        lines.append("--- Проверка ---")
        lines.append(json.dumps(verification, ensure_ascii=False, indent=2))
    elif plan.get("mode") != "apply":
        lines.append("Режим DRY-RUN: ничего не изменено.")
    return "\n".join(lines)


def update_sidecars(plan: dict[str, Any], forward: bool) -> int:
    updated = 0
    tmp_dir = Path(plan["library_root"]) / ".tmp"
    for su in plan["sidecar_updates"]:
        path = su["new_path"] if forward else su["old_path"]
        key = "new_slug" if forward else "old_slug"
        if not ml.p_isfile(path):
            continue
        obj = ml.read_json(path)
        if not isinstance(obj, dict):
            continue
        if su.get(key) is None:
            obj.pop("slug", None)
        else:
            obj["slug"] = su[key]
        ml.write_json(path, obj, tmp_dir=tmp_dir if ml.p_isdir(tmp_dir) else None)
        updated += 1
    return updated


def verify_after_apply(plan: dict[str, Any]) -> dict[str, Any]:
    library_root = Path(plan["library_root"])
    translator_db = Path(plan["translator_db"])
    tracker_db = Path(plan["tracker_db"])
    errors: list[str] = []
    warnings: list[str] = []
    db_checks: dict[str, Any] = {}

    for name, dbp in (("translator", translator_db), ("tracker", tracker_db)):
        conn = ml.connect_ro(dbp)
        try:
            integ = [r[0] for r in conn.execute("PRAGMA integrity_check")]
            fk = list(conn.execute("PRAGMA foreign_key_check"))
            db_checks[name] = {"integrity": integ, "foreign_key_violations": len(fk)}
            if integ != ["ok"]:
                errors.append(f"{name}: integrity_check={integ}")
            if fk:
                errors.append(f"{name}: foreign_key_check={len(fk)}")
        finally:
            conn.close()

    # Проверка путей переводчика
    expected_missing_new = {ml.norm_key(m["new_path"]): m for m in plan.get("expected_missing", [])}
    found_missing = 0
    unexpected_missing = []
    old_paths_left = []
    old_prefixes = [Path(se["old_folder"]) for se in plan["series"]]
    conn = ml.connect_ro(translator_db)
    try:
        for row in conn.execute("SELECT id, folder_path FROM titles"):
            fp = row["folder_path"]
            if not ml.is_within(fp, library_root):
                errors.append(f"titles вне библиотеки: {row['id']} {fp}")
            if not ml.p_isdir(fp):
                errors.append(f"titles.folder_path не существует: {row['id']} {fp}")
            for op in old_prefixes:
                if ml.is_within(fp, op):
                    old_paths_left.append(fp)
        for row in conn.execute("SELECT id, folder_path FROM chapters"):
            fp = row["folder_path"]
            if not ml.is_within(fp, library_root):
                errors.append(f"chapters вне библиотеки: {row['id']} {fp}")
            if not ml.p_isdir(fp):
                errors.append(f"chapters.folder_path не существует: {row['id']} {fp}")
            for op in old_prefixes:
                if ml.is_within(fp, op):
                    old_paths_left.append(fp)
        for row in conn.execute("SELECT id, file_path, clean_path FROM pages"):
            for field in ("file_path", "clean_path"):
                val = row[field]
                if val is None:
                    continue
                if not ml.is_within(val, library_root):
                    errors.append(f"pages.{field} вне библиотеки: {row['id']} {val}")
                for op in old_prefixes:
                    if ml.is_within(val, op):
                        old_paths_left.append(val)
                if ml.p_exists(val):
                    continue
                nk = ml.norm_key(val)
                if nk in expected_missing_new:
                    found_missing += 1
                else:
                    unexpected_missing.append((row["id"], field, val))
        if found_missing != len(expected_missing_new):
            errors.append(f"missing_as_expected={found_missing}, ожидалось {len(expected_missing_new)}")
        if unexpected_missing:
            errors.extend(f"Неожиданно отсутствует: {x}" for x in unexpected_missing[:20])
        if old_paths_left:
            errors.append(f"Остались старые пути ({len(old_paths_left)})")
        counts = {
            "titles": conn.execute("SELECT COUNT(*) FROM titles").fetchone()[0],
            "chapters": conn.execute("SELECT COUNT(*) FROM chapters").fetchone()[0],
            "pages": conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0],
            "text_blocks": conn.execute("SELECT COUNT(*) FROM text_blocks").fetchone()[0],
            "glossary": conn.execute("SELECT COUNT(*) FROM glossary").fetchone()[0],
        }
        db_checks["translator_counts"] = counts
    finally:
        conn.close()

    # Проверка raw_path трекера
    tk_conn = ml.connect_ro(tracker_db)
    try:
        raw_updates = plan.get("tracker_raw_updates", [])
        for ru in raw_updates:
            row = tk_conn.execute("SELECT raw_path, raw_pages FROM chapters WHERE id=?", (ru["tracker_chapter_id"],)).fetchone()
            if row is None or row["raw_path"] != ru["new_raw_path"]:
                errors.append(f"tracker chapter {ru['tracker_chapter_id']} raw_path не обновлён")
                continue
            rp = row["raw_path"]
            if not ml.is_within(rp, library_root) or not ml.p_isdir(rp):
                errors.append(f"tracker chapter {ru['tracker_chapter_id']} raw_path не существует: {rp}")
            img_count = len([
                f for f in ml.scan_tree(rp)
                if os.path.splitext(f["rel"])[1].lower() in ml.IMAGE_EXTS
            ])
            if img_count != row["raw_pages"]:
                errors.append(f"tracker chapter {ru['tracker_chapter_id']} raw_pages={row['raw_pages']} actual={img_count}")
        db_checks["tracker_counts"] = {
            "series": tk_conn.execute("SELECT COUNT(*) FROM series").fetchone()[0],
            "chapters": tk_conn.execute("SELECT COUNT(*) FROM chapters").fetchone()[0],
            "series_links": tk_conn.execute("SELECT COUNT(*) FROM series_links").fetchone()[0],
            "chapter_links": tk_conn.execute("SELECT COUNT(*) FROM chapter_links").fetchone()[0],
        }
    finally:
        tk_conn.close()

    # Инвентарь после (без sidecar)
    sidecar_new_norms = {ml.norm_key(s["new_path"]) for s in plan["sidecar_updates"]}
    files_after = ml.scan_tree(library_root)
    non_sidecars_after = [f for f in files_after if ml.norm_key(f["abs"]) not in sidecar_new_norms]
    inv_before = plan["inventory_before"]
    inv_after = {
        "all_files": len(files_after),
        "non_sidecar_files": len(non_sidecars_after),
        "non_sidecar_bytes": sum(f["size"] for f in non_sidecars_after),
    }
    if inv_after["non_sidecar_files"] != inv_before["non_sidecar_files"]:
        errors.append(f"Количество файлов изменилось: {inv_before['non_sidecar_files']} -> {inv_after['non_sidecar_files']}")
    if inv_after["non_sidecar_bytes"] != inv_before["non_sidecar_bytes"]:
        errors.append(f"Суммарный размер изменился: {inv_before['non_sidecar_bytes']} -> {inv_after['non_sidecar_bytes']}")

    # Sidecar проверка
    sidecar_problems = []
    for su in plan["sidecar_updates"]:
        path = su["new_path"]
        if not ml.p_isfile(path):
            sidecar_problems.append(f"нет sidecar: {path}")
            continue
        try:
            obj = ml.read_json(path)
            if not isinstance(obj, dict) or obj.get("uid") != su["uid"]:
                sidecar_problems.append(f"uid не совпал: {path}")
        except Exception as exc:
            sidecar_problems.append(f"ошибка чтения sidecar {path}: {exc}")
    if sidecar_problems:
        errors.extend(sidecar_problems[:20])

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "db": db_checks,
        "inventory_before": inv_before,
        "inventory_after": inv_after,
        "missing_files": found_missing,
        "sidecars_checked": len(plan["sidecar_updates"]),
    }


def backup_sqlite(src: Path, dst: Path) -> None:
    ml.backup_sqlite(src, dst)


def run_apply(plan: dict[str, Any], audit: dict[str, Any], backup_dir: Path) -> int:
    if plan.get("conflicts"):
        print("Применение остановлено: есть конфликты.", file=sys.stderr)
        print(f"См. отчёт: {backup_dir / 'report.txt'}", file=sys.stderr)
        return 2
    library_root = Path(plan["library_root"])
    tracker_db = Path(plan["tracker_db"])
    translator_db = Path(plan["translator_db"])
    for label, dbp in (("tracker", tracker_db), ("translator", translator_db)):
        if ml.is_sqlite_locked(dbp):
            raise ml.MigrationError(f"БД {label} заблокирована — остановите приложение: {dbp}")

    ml.p_makedirs(backup_dir)
    ml.write_json(backup_dir / "plan.json", plan)
    ml.write_json(backup_dir / "audit.json", audit)
    (backup_dir / "report.txt").write_text(render_report(plan), encoding="utf-8", newline="\n")

    # Бэкап БД
    if not (backup_dir / "backup_manifest.json").exists():
        for dbp in (tracker_db, translator_db):
            backup_sqlite(dbp, backup_dir / dbp.name)
            conn = sqlite3.connect(str(backup_dir / dbp.name))
            try:
                check = [r[0] for r in conn.execute("PRAGMA integrity_check")]
            finally:
                conn.close()
            if check != ["ok"]:
                raise ml.MigrationError(f"Бэкап {dbp.name} не прошёл integrity_check: {check}")
        ml.write_json(backup_dir / "backup_manifest.json", {
            "created_at": now_iso(),
            "operation": "rename_readable",
            "tracker_db": str(tracker_db),
            "translator_db": str(translator_db),
            "tracker_backup": str(backup_dir / tracker_db.name),
            "translator_backup": str(backup_dir / translator_db.name),
        })

    journal_path = backup_dir / "journal.jsonl"
    if not journal_path.exists():
        journal_path.write_text("", encoding="utf-8")

    # 1. Переименование глав внутри старых папок серий, затем самих серий.
    #    Такой порядок позволяет откатывать операции в обратном порядке.
    rename_ops: list[dict[str, Any]] = []
    for ce in plan["chapters"]:
        rename_ops.append({
            "kind": "chapter",
            "old": ce["fs_rename_old"],
            "new": ce["fs_rename_new"],
        })
    for se in plan["series"]:
        if ml.norm_key(se["old_folder"]) != ml.norm_key(se["new_folder"]):
            rename_ops.append({
                "kind": "series",
                "old": se["old_folder"],
                "new": se["new_folder"],
            })
    renamed = 0
    for op in rename_ops:
        old, new = op["old"], op["new"]
        if ml.norm_key(old) == ml.norm_key(new):
            continue
        if not ml.p_isdir(old):
            if ml.p_isdir(new):
                continue
            raise ml.MigrationError(f"Исходная папка не найдена: {old}")
        if ml.p_exists(new):
            raise ml.MigrationError(f"Целевая папка уже существует: {new}")
        ml.p_makedirs(os.path.dirname(new))
        os.rename(ml.long_path(old), ml.long_path(new))
        with open(ml.long_path(journal_path), "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({**op, "event": "renamed", "at": now_iso()}, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        renamed += 1

    # 2. Обновление БД переводчика одной транзакцией
    conn = ml.connect_rw(translator_db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            for tu in plan["translator_title_updates"]:
                cur = conn.execute(
                    "UPDATE titles SET folder_path=? WHERE id=?",
                    (tu["new_folder_path"], tu["id"]),
                )
                if cur.rowcount != 1:
                    raise ml.MigrationError(f"Не обновлён title id={tu['id']}")
            for cu in plan["translator_chapter_updates"]:
                cur = conn.execute(
                    "UPDATE chapters SET folder_path=? WHERE id=?",
                    (cu["new_folder_path"], cu["id"]),
                )
                if cur.rowcount != 1:
                    raise ml.MigrationError(f"Не обновлён chapter id={cu['id']}")
            for pu in plan["page_updates"]:
                cur = conn.execute(
                    "UPDATE pages SET file_path=?, clean_path=? WHERE id=?",
                    (pu["file_path_new"], pu["clean_path_new"], pu["page_id"]),
                )
                if cur.rowcount != 1:
                    raise ml.MigrationError(f"Не обновлена page id={pu['page_id']}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()

    # 3. Обновление raw_path трекера
    conn = ml.connect_rw(tracker_db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            for ru in plan["tracker_raw_updates"]:
                cur = conn.execute(
                    "UPDATE chapters SET raw_path=?, updated_at=? WHERE id=?",
                    (ru["new_raw_path"], ml.now_sql(), ru["tracker_chapter_id"]),
                )
                if cur.rowcount != 1:
                    raise ml.MigrationError(f"Не обновлён raw_path chapter id={ru['tracker_chapter_id']}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()

    # 4. Sidecar slug
    sidecars_updated = update_sidecars(plan, forward=True)

    verification = verify_after_apply(plan)
    verification["directories_renamed"] = renamed
    verification["sidecars_updated"] = sidecars_updated
    ml.write_json(backup_dir / "verification.json", verification)
    plan_after = dict(plan)
    plan_after["mode"] = "apply"
    ml.write_json(backup_dir / "plan.json", plan_after)
    final_report = render_report(plan_after, verification)
    (backup_dir / "report.txt").write_text(final_report, encoding="utf-8", newline="\n")
    print(final_report)
    print(f"\nОтчёт: {backup_dir / 'report.txt'}")
    return 0 if verification["ok"] else 3


def run_rollback(backup_dir: Path) -> int:
    plan_path = backup_dir / "plan.json"
    if not ml.p_isfile(plan_path):
        raise ml.MigrationError(f"Не найден plan.json в {backup_dir}")
    plan = ml.read_json(plan_path)
    tracker_db = Path(plan["tracker_db"])
    translator_db = Path(plan["translator_db"])
    library_root = Path(plan["library_root"])
    for label, dbp in (("tracker", tracker_db), ("translator", translator_db)):
        if ml.is_sqlite_locked(dbp):
            raise ml.MigrationError(f"БД {label} заблокирована — остановите приложение: {dbp}")
    report = [f"ROLLBACK переименования из {backup_dir}", f"Время: {now_iso()}", ""]
    # 1. Восстановить БД
    for dbp in (tracker_db, translator_db):
        bfile = backup_dir / dbp.name
        if ml.p_isfile(bfile):
            ml.restore_sqlite(bfile, dbp)
            report.append(f"БД восстановлена: {dbp}")
        else:
            report.append(f"ВНИМАНИЕ: бэкап не найден: {bfile}")
    # 2. Откатить переименования в обратном порядке
    journal_path = backup_dir / "journal.jsonl"
    records: list[dict[str, Any]] = []
    if ml.p_isfile(journal_path):
        for line in Path(journal_path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if obj.get("event") == "renamed":
                records.append(obj)
    if not records:
        # fallback: восстановить по плану: серии сначала, затем главы внутри старых серий
        for se in plan["series"]:
            if ml.norm_key(se["old_folder"]) != ml.norm_key(se["new_folder"]):
                records.append({"kind": "series", "old": se["old_folder"], "new": se["new_folder"]})
        for ce in plan["chapters"]:
            if ml.norm_key(ce["fs_rename_old"]) != ml.norm_key(ce["fs_rename_new"]):
                records.append({"kind": "chapter", "old": ce["fs_rename_old"], "new": ce["fs_rename_new"]})
    # В журнале порядок: главы, затем серии. Обратный порядок: серии, затем главы.
    errors = []
    restored = 0
    for rec in reversed(records):
        current, target = rec["new"], rec["old"]
        if ml.norm_key(current) == ml.norm_key(target):
            continue
        if not ml.p_exists(current):
            if ml.p_exists(target):
                continue
            errors.append(f"нет текущей папки при откате: {current}")
            continue
        if ml.p_exists(target):
            errors.append(f"целевая папка уже существует при откате: {target}")
            continue
        ml.p_makedirs(os.path.dirname(target))
        os.rename(ml.long_path(current), ml.long_path(target))
        restored += 1
    report.append(f"Папок возвращено: {restored} из {len(records)}")
    # 3. Вернуть slug sidecar
    sidecars_restored = update_sidecars(plan, forward=False)
    report.append(f"Sidecar обновлено (slug): {sidecars_restored}")
    if errors:
        report.append("Ошибки:")
        report.extend("  " + e for e in errors[:100])
    text = "\n".join(report) + "\n"
    (backup_dir / "rollback_report.txt").write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return 0 if not errors else 4


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Переименование папок библиотеки в читаемые названия")
    parser.add_argument(
        "--library-root",
        default=os.environ.get("MANGA_LIBRARY_ROOT") or str(ml.PROJECT_ROOT / "library"),
        help="Корень библиотеки (по умолчанию MANGA_LIBRARY_ROOT или <проект>/library)",
    )
    parser.add_argument("--tracker-db", default=str(DEFAULT_TRACKER_DB))
    parser.add_argument("--translator-db", default=str(DEFAULT_TRANSLATOR_DB))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", dest="apply", action="store_false")
    mode.add_argument("--apply", dest="apply", action="store_true")
    parser.set_defaults(apply=False)
    parser.add_argument("--backup-dir")
    parser.add_argument("--rollback", metavar="BACKUP_DIR")
    args = parser.parse_args(argv)

    try:
        if args.rollback:
            return run_rollback(Path(args.rollback).resolve())
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_dir = (
            Path(args.backup_dir).resolve()
            if args.backup_dir
            else (DEFAULT_BACKUP_BASE / f"rename_readable_{timestamp}").resolve()
        )
        plan, audit = build_plan(args, backup_dir)
        ml.p_makedirs(backup_dir)
        if not args.apply:
            ml.write_json(backup_dir / "plan.json", plan)
            ml.write_json(backup_dir / "audit.json", audit)
        report = render_report(plan)
        (backup_dir / "report.txt").write_text(report, encoding="utf-8", newline="\n")
        print(report)
        print(f"\nОтчёт: {backup_dir / 'report.txt'}")
        if not args.apply:
            return 0
        return run_apply(plan, audit, backup_dir)
    except ml.MigrationError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
