from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from ..library import (
    ensure_tmp_dir,
    refresh_chapter_sidecar,
    refresh_volume_sidecar_file,
    set_sidecar_operation,
    set_stage_state_in_db,
    delete_stage_state_in_db,
    update_translator_page_paths_in_db,
)
from .config import (
    CleanConfig,
    DEFAULT_SETTINGS,
    IMAGE_EXTS,
    SETTINGS_LIMITS,
)


def _natural_key(value: str) -> list[tuple[int, Any]]:
    parts = re.split(r"(\d+)", value)
    return [(0, int(part)) if part.isdigit() else (1, part.casefold()) for part in parts if part]


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _safe_name(name: str, fallback: str = "project") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return (cleaned or fallback)[:90]


def _dilate_binary(mask: np.ndarray, radius: int) -> np.ndarray:
    """Separable binary dilation with a (2r+1) square, numpy only."""
    if radius <= 0:
        return mask
    h = mask.copy()
    for shift in range(1, radius + 1):
        h[:, shift:] |= mask[:, :-shift]
        h[:, :-shift] |= mask[:, shift:]
    v = h.copy()
    for shift in range(1, radius + 1):
        v[shift:, :] |= h[:-shift, :]
        v[:-shift, :] |= h[shift:, :]
    return v


class ProjectError(Exception):
    """Domain error with a user-facing Russian message."""


class ProjectStore:
    def __init__(self, config: CleanConfig) -> None:
        self._lock = threading.RLock()
        self.config = config
        self.config.ensure_dirs()

    # ------------------------------------------------------------------ projects
    @staticmethod
    def _pid(name: str) -> str:
        return hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]

    def _dir_has_images(self, path: Path) -> bool:
        try:
            return any(
                entry.is_file() and not entry.name.startswith(".") and entry.suffix.lower() in IMAGE_EXTS
                for entry in path.iterdir()
            )
        except OSError:
            return False

    def _page_files(self, project_dir: Path) -> list[Path]:
        files = []
        try:
            for entry in project_dir.iterdir():
                if entry.is_file() and not entry.name.startswith(".") and entry.suffix.lower() in IMAGE_EXTS:
                    files.append(entry)
        except OSError:
            return []
        files.sort(key=lambda p: _natural_key(p.name))
        return files

    def _clean_source_dir(self, entity_dir: Path) -> tuple[Path | None, str | None]:
        """Источник для чистки — единая папка raw (плюс legacy-fallback)."""
        raw_dir = entity_dir / "raw"
        if raw_dir.is_dir() and self._dir_has_images(raw_dir):
            return raw_dir, "raw"
        for stage in ("upscale", "retouch", "translation"):
            candidate = entity_dir / stage
            if candidate.is_dir() and self._dir_has_images(candidate):
                return candidate, stage
        return None, None

    def _scan(self) -> list[dict[str, Any]]:
        projects: list[dict[str, Any]] = []
        seen: set[str] = set()

        def add(name: str, path: Path, **extra: Any) -> None:
            pid = extra.pop("id", None) or self._pid(name)
            if pid in seen:
                return
            seen.add(pid)
            projects.append({"id": pid, "name": name, "path": path, **extra})

        # 1. Ручные проекты: папки в корне /projects (как в исходной студии).
        try:
            entries = list(self.config.projects_dir.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            if self._dir_has_images(entry):
                add(
                    entry.name,
                    entry,
                    kind="manual",
                    project_name="Ручные проекты",
                    entity_type="manual",
                    entity_label=entry.name,
                )

        # 2. Raw-главы трекера в библиотеке:
        #    <library_root>/series/<серия>/chapters/<глава>/raw
        #pid стабилен и привязан к UID главы, а не к имени папки.
        library_root = self.config.library_root or self.config.raw_dir
        if library_root and library_root.is_dir():
            series_root = library_root / "series"
            if series_root.is_dir():
                try:
                    series_dirs = sorted(series_root.iterdir(), key=lambda p: _natural_key(p.name))
                except OSError:
                    series_dirs = []
                for series_dir in series_dirs:
                    if not series_dir.is_dir() or series_dir.name.startswith("."):
                        continue
                    chapters_root = series_dir / "chapters"
                    if chapters_root.is_dir():
                        try:
                            chapter_dirs = sorted(
                                (child for child in chapters_root.iterdir() if child.is_dir() and not child.name.startswith(".")),
                                key=lambda p: _natural_key(p.name),
                            )
                        except OSError:
                            chapter_dirs = []
                    else:
                        chapter_dirs = []
                    for chapter_dir in chapter_dirs:
                        source_dir, source_stage = self._clean_source_dir(chapter_dir)
                        if source_dir is None:
                            continue
                        sidecar = self._read_json(chapter_dir / "chapter.json", {})
                        uid = sidecar.get("uid") if isinstance(sidecar, dict) else None
                        if not uid:
                            continue
                        pid = self._pid(f"library:{uid}")
                        series_side = self._read_json(series_dir / "series.json", {})
                        series_side = series_side if isinstance(series_side, dict) else {}
                        add(
                            f"{series_dir.name}/{chapter_dir.name}",
                            source_dir,
                            id=pid,
                            kind="library",
                            project_name=series_dir.name,
                            series_title=series_dir.name,
                            series_id=series_side.get("tracker_series_id"),
                            entity_type="chapter",
                            entity_label=chapter_dir.name,
                            chapter_dir=chapter_dir,
                            result_dir=chapter_dir / "raw",
                            chapter_uid=uid,
                            source_stage=source_stage,
                        )
                    # Тома серии: чистка прямо над томом (один раз на все главы).
                    volumes_root = series_dir / "volumes"
                    if volumes_root.is_dir():
                        try:
                            volume_dirs = sorted(
                                (
                                    child
                                    for child in volumes_root.iterdir()
                                    if child.is_dir() and not child.name.startswith(".")
                                ),
                                key=lambda p: _natural_key(p.name),
                            )
                        except OSError:
                            volume_dirs = []
                        for volume_dir in volume_dirs:
                            source_dir, source_stage = self._clean_source_dir(volume_dir)
                            if source_dir is None:
                                continue
                            sidecar = self._read_json(volume_dir / "volume.json", {})
                            uid = sidecar.get("uid") if isinstance(sidecar, dict) else None
                            if not uid:
                                continue
                            pid = self._pid(f"library:{uid}")
                            volume_side = self._read_json(volume_dir / "volume.json", {})
                            volume_side = volume_side if isinstance(volume_side, dict) else {}
                            add(
                                f"{series_dir.name}/{volume_dir.name}",
                                source_dir,
                                id=pid,
                                kind="volume",
                                project_name=series_dir.name,
                                series_title=series_dir.name,
                                series_id=volume_side.get("tracker_series_id"),
                                entity_type="volume",
                                entity_label=volume_dir.name,
                                volume_dir=volume_dir,
                                result_dir=volume_dir / "raw",
                                volume_uid=uid,
                                source_stage=source_stage,
                            )

        projects.sort(key=lambda p: _natural_key(p["name"]))
        return projects

    def resolve(self, pid: str) -> dict[str, Any]:
        for project in self._scan():
            if project["id"] == pid:
                files = self._page_files(project["path"])
                project["files"] = files
                if files:
                    try:
                        with Image.open(files[0]) as im:
                            project["ref_width"], project["ref_height"] = im.size
                    except Exception:
                        project["ref_width"], project["ref_height"] = 1125, 1600
                else:
                    project["ref_width"], project["ref_height"] = 1125, 1600
                return project
        raise KeyError(pid)

    # ------------------------------------------------------------------ json io
    @staticmethod
    def _read_json(path: Path, default: Any) -> Any:
        try:
            with path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return default

    @staticmethod
    def _write_json(path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    def _state_path(self, pid: str) -> Path:
        return self.config.state_dir / pid / "state.json"

    def _manifest_path(self, pid: str) -> Path:
        # Манифест результатов — служебный JSON на SSD, не в папке этапа.
        return self.config.state_dir / pid / "manifest.json"

    @staticmethod
    def _legacy_manifest_path(output_dir: Path, pid: str) -> Path:
        return output_dir / pid / "manifest.json"

    def _result_dir(self, project: dict[str, Any]) -> Path:
        result_dir = project.get("result_dir")
        if result_dir:
            return Path(result_dir)
        # Операции применяются к исходникам прямо в их папке.
        return Path(project["path"])

    def result_root(self, pid: str) -> Path:
        project = self.resolve(pid)
        return self._result_dir(project)

    def _sync_sidecar(self, project: dict[str, Any]) -> None:
        root = self.config.library_root or self.config.raw_dir
        try:
            volume_dir = project.get("volume_dir")
            if volume_dir:
                refresh_volume_sidecar_file(Path(volume_dir), root)
                return
            chapter_dir = project.get("chapter_dir")
            if chapter_dir:
                refresh_chapter_sidecar(Path(chapter_dir), root=root, create=False)
        except Exception:
            pass

    def _load_state(self, pid: str, project_name: str = "") -> dict[str, Any]:
        raw = self._read_json(self._state_path(pid), {})
        if not isinstance(raw, dict):
            raw = {}
        strokes = raw.get("strokes") if isinstance(raw.get("strokes"), list) else []
        raw_settings = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
        settings = self._clean_settings(raw_settings)
        coverage = raw.get("coverage")
        if not isinstance(coverage, (int, float)):
            coverage = 0.0
        return {
            "project_name": project_name or raw.get("project_name", ""),
            "strokes": strokes,
            "settings": settings,
            "updated_at": raw.get("updated_at"),
            "coverage": float(coverage),
        }

    def _load_manifest(self, pid: str) -> dict[str, Any]:
        path = self._manifest_path(pid)
        if not path.is_file():
            legacy = self._legacy_manifest_path(self.config.output_dir, pid)
            if legacy.is_file():
                path = legacy
        raw = self._read_json(path, {})
        if not isinstance(raw, dict):
            raw = {}
        pages = raw.get("pages") if isinstance(raw.get("pages"), dict) else {}
        return {
            "mask_hash": raw.get("mask_hash"),
            "settings": self._clean_settings(raw.get("settings") if isinstance(raw.get("settings"), dict) else {}),
            "pages": pages,
        }

    # ------------------------------------------------------------------ settings / mask
    @staticmethod
    def _clean_settings(raw: dict[str, Any]) -> dict[str, int]:
        clean: dict[str, int] = {}
        for key, (lo, hi) in SETTINGS_LIMITS.items():
            value = raw.get(key, DEFAULT_SETTINGS[key]) if isinstance(raw, dict) else DEFAULT_SETTINGS[key]
            try:
                number = int(round(float(value)))
            except (TypeError, ValueError):
                number = DEFAULT_SETTINGS[key]
            clean[key] = max(lo, min(hi, number))
        return clean

    @staticmethod
    def _mask_hash(strokes: list[dict[str, Any]], settings: dict[str, int]) -> str | None:
        if not strokes:
            return None
        payload = json.dumps(
            {"strokes": strokes, "settings": settings},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _normalize_payload(strokes: Any, settings: Any) -> tuple[list[dict[str, Any]], dict[str, int]]:
        if not isinstance(strokes, list):
            raise ProjectError("Некорректный формат маски: ожидается список штрихов.")
        if len(strokes) > 5000:
            raise ProjectError("Слишком много штрихов для одной маски.")
        clean_settings = ProjectStore._clean_settings(settings if isinstance(settings, dict) else {})
        clean_strokes: list[dict[str, Any]] = []
        total_points = 0
        for raw_stroke in strokes:
            if not isinstance(raw_stroke, dict):
                continue
            raw_points = raw_stroke.get("points")
            if not isinstance(raw_points, list):
                continue
            points: list[list[float]] = []
            for point in raw_points:
                if not isinstance(point, (list, tuple)) or len(point) < 2:
                    continue
                try:
                    x = float(point[0])
                    y = float(point[1])
                except (TypeError, ValueError):
                    continue
                if not (math.isfinite(x) and math.isfinite(y)):
                    continue
                points.append([round(max(0.0, min(1.0, x)), 5), round(max(0.0, min(1.0, y)), 5)])
            if not points:
                continue
            total_points += len(points)
            if total_points > 250000:
                raise ProjectError("Маска слишком подробная. Уменьшите количество штрихов.")
            try:
                width = float(raw_stroke.get("width", 0.03))
            except (TypeError, ValueError):
                width = 0.03
            if not math.isfinite(width):
                width = 0.03
            width = max(0.0005, min(0.65, width))
            clean_strokes.append(
                {
                    "points": points,
                    "width": round(width, 5),
                    "erase": bool(raw_stroke.get("erase", False)),
                }
            )
        return clean_strokes, clean_settings

    def rasterize_mask(
        self,
        strokes: list[dict[str, Any]],
        settings: dict[str, int],
        width: int,
        height: int,
        ref_width: int,
        apply_dilation: bool = True,
    ) -> Image.Image:
        """Rasterize normalized vector strokes into a binary ('L', 0/255) mask."""
        ss = 2
        sw, sh = width * ss, height * ss
        canvas = Image.new("L", (sw, sh), 0)
        draw = ImageDraw.Draw(canvas)
        for stroke in strokes:
            pts = stroke.get("points") or []
            if not pts:
                continue
            fill = 0 if stroke.get("erase") else 255
            line_w = max(1, int(round(float(stroke.get("width", 0.03)) * sw)))
            scaled = [(float(p[0]) * (sw - 1), float(p[1]) * (sh - 1)) for p in pts]
            radius = line_w / 2.0
            if len(scaled) >= 2:
                draw.line(scaled, fill=fill, width=line_w, joint="curve")
            for px, py in (scaled if len(scaled) <= 2 else (scaled[0], scaled[-1])):
                draw.ellipse((px - radius, py - radius, px + radius, py + radius), fill=fill)
        small = canvas.resize((width, height), Image.Resampling.LANCZOS)
        arr = np.asarray(small, dtype=np.uint8) > 127
        if apply_dilation:
            scale = width / max(1, ref_width)
            dilate_px = int(round(settings.get("dilate", 0) * scale))
            if dilate_px > 0:
                arr = _dilate_binary(arr, dilate_px)
        out = Image.fromarray((arr.astype(np.uint8)) * 255, mode="L")
        return out

    def _mask_summary(self, project: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        strokes = state["strokes"]
        settings = state["settings"]
        total_points = sum(len(s.get("points") or []) for s in strokes if isinstance(s, dict))
        coverage = float(state.get("coverage", 0.0))
        # A mask whose every pixel was erased (e.g. with the eraser) is empty even
        # though the stroke history is non-empty.
        effective = bool(strokes) and coverage > 0.0
        return {
            "exists": effective,
            "stroke_count": len(strokes),
            "point_count": total_points,
            "mask_hash": self._mask_hash(strokes, settings) if effective else None,
            "updated_at": state.get("updated_at"),
            "settings": settings,
            "coverage": round(coverage, 6),
            "reference_width": int(project.get("ref_width", 1125)),
            "reference_height": int(project.get("ref_height", 1600)),
        }

    def get_mask(self, pid: str) -> dict[str, Any]:
        with self._lock:
            project = self.resolve(pid)
            state = self._load_state(pid, project["name"])
            summary = self._mask_summary(project, state)
            summary["strokes"] = state["strokes"]
            return summary

    def save_mask(self, pid: str, strokes: Any, settings: Any) -> dict[str, Any]:
        with self._lock:
            project = self.resolve(pid)
            clean_strokes, clean_settings = self._normalize_payload(strokes, settings)
            coverage = 0.0
            if clean_strokes:
                mask = self.rasterize_mask(
                    clean_strokes,
                    clean_settings,
                    project["ref_width"],
                    project["ref_height"],
                    project["ref_width"],
                )
                hist = mask.histogram()
                coverage = hist[255] / max(1, project["ref_width"] * project["ref_height"])
            state = {
                "project_name": project["name"],
                "strokes": clean_strokes,
                "settings": clean_settings,
                "updated_at": _iso_now(),
                "coverage": coverage,
            }
            self._write_json(self._state_path(pid), state)
            summary = self._mask_summary(project, state)
            summary["strokes"] = clean_strokes
            return summary

    # ------------------------------------------------------------------ results bookkeeping
    def _result_is_valid(
        self,
        manifest: dict[str, Any],
        mask_hash: str | None,
        settings: dict[str, int],
        filename: str,
        output_path: Path,
    ) -> tuple[bool, dict[str, Any] | None]:
        entry = manifest["pages"].get(filename)
        if not entry or not output_path.is_file():
            return False, None
        if not mask_hash or manifest.get("mask_hash") != mask_hash:
            return False, entry
        if manifest.get("settings") != settings:
            return False, entry
        return True, entry

    @staticmethod
    def _output_names(files: list[Path]) -> dict[str, str]:
        """Map source filename -> unique PNG output name."""
        used: set[str] = set()
        mapping: dict[str, str] = {}
        for index, path in enumerate(files):
            stem = _safe_name(path.stem, f"page_{index + 1:04d}")
            candidate = f"{stem}.png"
            if candidate.casefold() in used:
                candidate = f"{stem}_{index + 1:04d}.png"
            used.add(candidate.casefold())
            mapping[path.name] = candidate
        return mapping

    def _project_base(self, project: dict[str, Any]) -> dict[str, Any]:
        pid = project["id"]
        files: list[Path] = project["files"]
        state = self._load_state(pid, project["name"])
        summary = self._mask_summary(project, state)
        manifest = self._load_manifest(pid)
        valid_count = 0
        existing_count = 0
        for source in files:
            valid, _entry = self._result_is_valid(
                manifest, summary["mask_hash"], summary["settings"], source.name, source
            )
            if valid:
                valid_count += 1
                existing_count += 1
        try:
            size_bytes = sum(f.stat().st_size for f in files)
        except OSError:
            size_bytes = 0
        return {
            "id": pid,
            "name": project["name"],
            "kind": project.get("kind", "manual"),
            "project_name": project.get("project_name") or project["name"],
            "series_title": project.get("series_title") or project.get("project_name") or project["name"],
            "series_id": project.get("series_id"),
            "entity_type": project.get("entity_type") or ("volume" if project.get("kind") == "volume" else "chapter"),
            "entity_label": project.get("entity_label") or project["name"],
            "source_stage": project.get("source_stage"),
            "page_count": len(files),
            "width": project["ref_width"],
            "height": project["ref_height"],
            "size_bytes": size_bytes,
            "processed_count": valid_count,
            "existing_count": existing_count,
            "stale_count": max(0, existing_count - valid_count),
            "mask": {k: v for k, v in summary.items() if k != "strokes"},
        }

    def list_projects(self) -> list[dict[str, Any]]:
        with self._lock:
            projects = self._scan()
            result: list[dict[str, Any]] = []
            for project in projects:
                project = self.resolve(project["id"])
                result.append(self._project_base(project))
            return result

    def get_project(self, pid: str) -> dict[str, Any]:
        with self._lock:
            project = self.resolve(pid)
            base = self._project_base(project)
            base["output_dir"] = str(self._result_dir(project))
            return base

    def get_pages(self, pid: str) -> list[dict[str, Any]]:
        with self._lock:
            project = self.resolve(pid)
            files: list[Path] = project["files"]
            pid = project["id"]
            state = self._load_state(pid, project["name"])
            summary = self._mask_summary(project, state)
            manifest = self._load_manifest(pid)
            names = self._output_names(files)
            pages: list[dict[str, Any]] = []
            for index, source in enumerate(files):
                try:
                    stat = source.stat()
                    mtime = stat.st_mtime_ns
                    with Image.open(source) as im:
                        width, height = im.size
                except Exception:
                    width, height, mtime = 0, 0, 0
                valid, entry = self._result_is_valid(
                    manifest, summary["mask_hash"], summary["settings"], source.name, source
                )
                result_meta = None
                if valid:
                    result_meta = {
                        "exists": True,
                        "valid": True,
                        "processed_at": entry.get("processed_at") if isinstance(entry, dict) else None,
                        "url": f"/api/clean/projects/{pid}/pages/{index}/image?variant=result&v={mtime}",
                        "thumb_url": f"/api/clean/projects/{pid}/pages/{index}/thumb?variant=result&v={mtime}",
                    }
                pages.append(
                    {
                        "index": index,
                        "filename": source.name,
                        "width": width,
                        "height": height,
                        "size": stat.st_size if mtime else 0,
                        "url": f"/api/clean/projects/{pid}/pages/{index}/image?variant=original&v={mtime}",
                        "thumb_url": f"/api/clean/projects/{pid}/pages/{index}/thumb?variant=original&v={mtime}",
                        "result": result_meta,
                        "output_filename": names[source.name],
                    }
                )
            return pages

    def source_file(self, pid: str, index: int) -> tuple[Path, dict[str, Any]]:
        project = self.resolve(pid)
        files: list[Path] = project["files"]
        if index < 0 or index >= len(files):
            raise IndexError(index)
        return files[index], project

    def result_file(self, pid: str, index: int) -> tuple[Path, dict[str, Any], str]:
        project = self.resolve(pid)
        files: list[Path] = project["files"]
        if index < 0 or index >= len(files):
            raise IndexError(index)
        # Результат операции уже находится в raw на месте исходной страницы.
        return files[index], project, files[index].name

    def save_result_image(
        self,
        pid: str,
        project: dict[str, Any],
        index: int,
        image: Image.Image,
        settings: dict[str, int],
        mask_hash: str,
    ) -> dict[str, Any]:
        """Заменяет страницу исходника в raw очищенным PNG и обновляет метаданные."""
        with self._lock:
            files: list[Path] = project["files"]
            source = files[index]
            target = source if source.suffix.lower() == ".png" else source.with_suffix(".png")
            pages_dir = target.parent
            pages_dir.mkdir(parents=True, exist_ok=True)
            if self.config.library_root and project.get("chapter_dir"):
                tmp_dir = ensure_tmp_dir(self.config.library_root)
            else:
                tmp_dir = pages_dir
            tmp = tmp_dir / f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp"
            image.save(tmp, format="PNG", compress_level=6)
            os.replace(tmp, target)
            if target != source and source.exists():
                try:
                    source.unlink()
                except OSError:
                    pass
            manifest = self._load_manifest(pid)
            if manifest.get("mask_hash") != mask_hash or manifest.get("settings") != settings:
                manifest = {"mask_hash": mask_hash, "settings": settings, "pages": {}}
            if source.name != target.name:
                manifest["pages"].pop(source.name, None)
            processed_at = _iso_now()
            manifest["pages"][target.name] = {
                "output": target.name,
                "processed_at": processed_at,
            }
            manifest["updated_at"] = processed_at
            self._write_json(self._manifest_path(pid), manifest)
            if self.config.db_path and target != source:
                update_translator_page_paths_in_db(
                    self.config.db_path, {str(source): str(target)}
                )
            uid = project.get("chapter_uid") or project.get("volume_uid")
            if uid and self.config.db_path:
                set_stage_state_in_db(
                    self.config.db_path,
                    uid,
                    "retouch",
                    "ready",
                    details={"pages": len(files)},
                )
            entity_dir = project.get("chapter_dir") or project.get("volume_dir")
            if entity_dir:
                set_sidecar_operation(entity_dir, "retouch", True, root=self.config.library_root)
            self._sync_sidecar(project)
            return {
                "output": target.name,
                "processed_at": processed_at,
                "mtime_ns": target.stat().st_mtime_ns,
            }

    def reset_results(self, pid: str) -> None:
        with self._lock:
            project = self.resolve(pid)
            thumbs = self.config.thumbs_dir / pid
            if thumbs.exists():
                shutil.rmtree(thumbs, ignore_errors=True)
            manifest = self._manifest_path(pid)
            if manifest.exists():
                try:
                    manifest.unlink()
                except OSError:
                    pass
            uid = project.get("chapter_uid") or project.get("volume_uid")
            if uid and self.config.db_path:
                delete_stage_state_in_db(self.config.db_path, uid, "retouch")
            entity_dir = project.get("chapter_dir") or project.get("volume_dir")
            if entity_dir:
                set_sidecar_operation(entity_dir, "retouch", False, root=self.config.library_root)
            self._sync_sidecar(project)

    # ------------------------------------------------------------------ thumbnails
    def ensure_thumb(self, pid: str, index: int, variant: str) -> Path:
        # Thumbnails are requested in parallel (sidebar, filmstrip, stage), so
        # generation and os.replace must be serialized on Windows.
        with self._lock:
            project = self.resolve(pid)
            files: list[Path] = project["files"]
            if index < 0 or index >= len(files):
                raise IndexError(index)
            if variant == "result":
                source = self._result_dir(project) / self._output_names(files)[files[index].name]
                if not source.is_file():
                    raise FileNotFoundError(source)
            else:
                source = files[index]
            try:
                mtime = source.stat().st_mtime_ns
                size = source.stat().st_size
            except OSError as exc:
                raise FileNotFoundError(source) from exc
            cache_dir = self.config.thumbs_dir / pid
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_path = cache_dir / f"{variant}_{index:04d}_{mtime}_{size}.jpg"
            if cache_path.is_file() and cache_path.stat().st_size > 0:
                return cache_path
            with Image.open(source) as im:
                im = im.convert("RGB")
                im.thumbnail((200, 280), Image.Resampling.LANCZOS)
                tmp = cache_dir / f".{cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
                try:
                    im.save(tmp, format="JPEG", quality=84, optimize=True)
                    os.replace(tmp, cache_path)
                except OSError:
                    # Another process/request may have created the same cache file.
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                    if not cache_path.is_file():
                        raise
            # Drop older cached versions of the same thumbnail.
            for old in cache_dir.glob(f"{variant}_{index:04d}_*.jpg"):
                if old != cache_path:
                    try:
                        old.unlink()
                    except OSError:
                        pass
            return cache_path
