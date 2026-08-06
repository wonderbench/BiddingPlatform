"""Worker 进程桩：周期性心跳，暂不认领 Job。"""

import logging
import time

from app.core.config import get_settings

HEARTBEAT_INTERVAL_SEC = 30

logger = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = get_settings()
    logger.info(
        "Worker stub started (env=%s, sqlite=%s)",
        settings.APP_ENV,
        settings.SQLITE_PATH,
    )
    while True:
        logger.info("worker heartbeat")
        time.sleep(HEARTBEAT_INTERVAL_SEC)


if __name__ == "__main__":
    main()
