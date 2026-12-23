from __future__ import annotations

import argparse
import logging
import traceback

from scanlate.startup_errors import EXIT_STARTUP_ERROR, print_startup_error


def main() -> None:
    parser = argparse.ArgumentParser(description="Standard Scanlate — трекер, библиотека и перевод манги")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="Не открывать браузер автоматически")
    parser.add_argument("--reload", action="store_true", help="Режим разработки (перезагрузка кода)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    try:
        import uvicorn

        from scanlate.main import create_unified_app
        from scanlate.startup import open_browser_when_ready
        from scanlate.tracker.config import Config
    except Exception as exc:  # noqa: BLE001 - показываем понятную причину вместо голого traceback
        traceback.print_exc()
        print_startup_error(exc)
        raise SystemExit(EXIT_STARTUP_ERROR) from None

    config = Config.from_env()
    if not config.frontend_dist or not (config.frontend_dist / "index.html").is_file():
        logging.getLogger(__name__).warning(
            "Интерфейс не собран (%s). Выполните: cd frontend\\web && npm install && npm run build",
            config.frontend_dist,
        )

    url = f"http://{args.host}:{args.port}"
    if not args.no_browser:
        open_browser_when_ready(url, host=args.host, port=args.port)

    try:
        if args.reload:
            uvicorn.run("scanlate.main:app", host=args.host, port=args.port, reload=True, log_level="info")
        else:
            uvicorn.run(create_unified_app(config), host=args.host, port=args.port, log_level="info")
    except KeyboardInterrupt:
        return
    except SystemExit as exc:
        code = exc.code
        if code in (None, 0):
            return
        print_startup_error(None, detail=f"uvicorn exit code {code}")
        raise SystemExit(EXIT_STARTUP_ERROR) from None
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        print_startup_error(exc)
        raise SystemExit(EXIT_STARTUP_ERROR) from None


if __name__ == "__main__":
    main()
