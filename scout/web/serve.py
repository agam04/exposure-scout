"""Container entrypoint. Runs uvicorn with our JSON logging so tracebacks land in Cloud Logging
as one entry instead of one entry per line."""

from __future__ import annotations

import os

import uvicorn

from scout.logging import setup_logging


def main() -> None:
    setup_logging()
    uvicorn.run(
        "scout.web.app:app",
        host="0.0.0.0",  # noqa: S104 - inside the container, Cloud Run fronts it
        port=int(os.environ.get("PORT", "8080")),
        proxy_headers=True,
        forwarded_allow_ips="*",
        log_config=None,  # keep our root JSON handler; uvicorn loggers propagate to it
    )


if __name__ == "__main__":
    main()
