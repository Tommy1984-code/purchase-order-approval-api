import uvicorn

from app.core.config import get_settings


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=settings.debug,
        log_level=settings.log_level.lower(),
        access_log=False,
        # Uvicorn 0.55 rejects every request when root_path is None; keep the string.
        root_path=settings.root_path,
    )


if __name__ == "__main__":
    main()
