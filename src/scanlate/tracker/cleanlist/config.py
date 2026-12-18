from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ..config import Config

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}

DEFAULT_SETTINGS = {
    "dilate": 4,     # px (at reference page width) added around the painted mask
    "context": 128,  # px (at reference page width) of surrounding page sent to the model
    "max_side": 1600,  # max side of one cluster crop fed to the model
}
SETTINGS_LIMITS = {
    "dilate": (0, 24),
    "context": (32, 384),
    "max_side": (384, 2048),
}

STATIC_DIR = Path(__file__).resolve().parent / "static"


@dataclass(frozen=True)
class CleanConfig:
    """Пути студии ретуши.

    Служебные данные (маски, манифесты результатов, миниатюры) остаются на SSD
    в data/cleanlist. Страницы raw и результаты ретуши живут в библиотеке:
    <library_root>/series/.../<chapter>/raw и .../<chapter>/retouch.
    output/ и projects/ остаются только для ручных legacy-проектов.
    """

    projects_dir: Path        # ручные проекты-сканы (корень/projects)
    raw_dir: Path             # корень библиотеки (legacy-имя поля)
    model_dir: Path           # веса LaMa (корень/model)
    output_dir: Path          # legacy-результаты ручных проектов (корень/output/<id>/pages)
    data_dir: Path            # служебные данные студии (data/cleanlist)
    thumbs_dir: Path
    state_dir: Path
    static_dir: Path
    library_root: Path | None = None
    db_path: Path | None = None

    @classmethod
    def from_app_config(cls, config: Config, library_root: str | Path | None = None) -> "CleanConfig":
        base = config.base_dir
        data = config.data_dir
        service = data / "cleanlist"
        root = Path(library_root or config.library_root).expanduser().resolve()
        db_path: Path | None = None
        db_url = str(config.db_url)
        if db_url.startswith("sqlite:///"):
            candidate = Path(db_url[len("sqlite:///"):])
            db_path = candidate if candidate.is_absolute() else (config.base_dir / candidate)
        models_env = (os.environ.get("MANGA_MODELS_DIR") or "").strip()
        models_root = Path(models_env).expanduser() if models_env else (base / "models")
        if not models_root.is_absolute():
            models_root = (base / models_root).resolve()
        return cls(
            projects_dir=base / "projects",
            raw_dir=root,
            # Общая с переводчиком модель LaMa (models/clean-lama).
            model_dir=models_root / "clean-lama",
            output_dir=base / "output",
            data_dir=service,
            thumbs_dir=service / "thumbs",
            state_dir=service / "projects",
            static_dir=STATIC_DIR,
            library_root=root,
            db_path=db_path,
        )

    def ensure_dirs(self) -> None:
        for path in (
            self.projects_dir,
            self.data_dir,
            self.thumbs_dir,
            self.state_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
