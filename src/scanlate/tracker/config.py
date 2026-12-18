from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _default_base_dir() -> Path:
    # src/scanlate/tracker/config.py -> корень проекта
    return Path(__file__).resolve().parents[3]


def _default_library_root(base_dir: Path) -> Path:
    env = os.environ.get("MANGA_LIBRARY_ROOT")
    if env and env.strip():
        return Path(env.strip()).expanduser().resolve()
    return (base_dir / "library").resolve()


@dataclass(frozen=True)
class Config:
    base_dir: Path
    data_dir: Path
    db_url: str
    frontend_dist: Path | None = None
    translator_ui_dist: Path | None = None
    library_root: Path | None = None
    translator_url: str | None = None
    upscaler_exe: Path | str | None = None

    def __post_init__(self) -> None:
        if self.library_root is None:
            object.__setattr__(self, "library_root", _default_library_root(self.base_dir))
        else:
            root = Path(self.library_root).expanduser()
            if not root.is_absolute():
                root = Path(self.base_dir) / root
            object.__setattr__(self, "library_root", root.resolve())
        if self.upscaler_exe is not None:
            exe = Path(self.upscaler_exe).expanduser()
            if not exe.is_absolute():
                exe = Path(self.base_dir) / exe
            object.__setattr__(self, "upscaler_exe", exe.resolve(strict=False))
        if not self.translator_url:
            object.__setattr__(
                self,
                "translator_url",
                (os.environ.get("MANGA_TRANSLATOR_URL") or "http://127.0.0.1:8765/translator").strip().rstrip("/"),
            )

    @classmethod
    def from_env(cls) -> "Config":
        base_dir = Path(os.environ.get("MANGA_TRACKER_HOME", _default_base_dir())).resolve()
        data_dir = Path(os.environ.get("MANGA_TRACKER_DATA_DIR", base_dir / "data")).resolve()
        db_url = os.environ.get("MANGA_TRACKER_DB_URL") or f"sqlite:///{data_dir / 'scanlate.db'}"
        data_dir.mkdir(parents=True, exist_ok=True)
        dist = base_dir / "frontend" / "web" / "dist"
        translator_ui_dist = base_dir / "frontend" / "translator_ui" / "out"
        env_library = os.environ.get("MANGA_LIBRARY_ROOT")
        library_root = (
            Path(env_library.strip()).expanduser().resolve()
            if env_library and env_library.strip()
            else _default_library_root(base_dir)
        )
        env_upscaler = (
            os.environ.get("MANGA_UPSCALER_EXE")
            or os.environ.get("MANGAIANAI_UPSCALE_EXE")
            or ""
        ).strip().strip('"')
        upscaler_exe = Path(env_upscaler).expanduser().resolve(strict=False) if env_upscaler else None
        return cls(
            base_dir=base_dir,
            data_dir=data_dir,
            db_url=db_url,
            frontend_dist=dist,
            translator_ui_dist=translator_ui_dist,
            library_root=library_root,
            upscaler_exe=upscaler_exe,
        )

    def resolve_path(self, value: str | Path, root: Path | str | None = None) -> Path:
        """Путь артефакта: относительные пути строятся от корня библиотеки.

        Выход за пределы корня библиотеки — ошибка (ValueError).
        """
        return self.resolve_library_path(value, root=root)

    def resolve_library_path(self, value: str | Path, root: Path | str | None = None) -> Path:
        """Путь внутри корня библиотеки; выход за её пределы — ошибка."""
        base = Path(root).expanduser().resolve() if root is not None else Path(self.library_root).resolve()
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = base / path
        resolved = path.resolve()
        try:
            resolved.relative_to(base)
        except ValueError as exc:
            raise ValueError(f"Путь вне библиотеки {base}: {value}") from exc
        return resolved
