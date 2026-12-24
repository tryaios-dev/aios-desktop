"""The backend's content-free file log (aios_common.logging retention). Access lines are off.

Its own small module so that backend.exe sets up logging before it loads the rest of the backend
(Ready for testing S2); ``aios_backend.main`` re-exports it for the other callers.
"""

import logging

from aios_backend.config import Settings
from aios_common.logging import file_handler


def configure_logging(settings: Settings) -> None:
    """Content-free file log (aios_common.logging retention). Access lines are off (paths)."""
    handler: logging.Handler = logging.NullHandler()
    if settings.log_file is not None:
        # Content-free, rotating, and the folder kept within 14 days and 20 MB (M-21).
        handler = file_handler(settings.log_file, "backend")
    for name in ("aios", "uvicorn.error", "alembic"):
        logger = logging.getLogger(name)
        logger.handlers = [handler]
        logger.propagate = False
        logger.setLevel(logging.INFO if name == "aios" else logging.WARNING)
    logging.getLogger("uvicorn.access").disabled = True
