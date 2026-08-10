import logging
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")
logger = logging.getLogger(__name__)


def with_backoff(operation: str, func: Callable[[], T], attempts: int = 3) -> T:
    """Run a network operation with 1s/2s exponential delays."""
    for attempt in range(1, attempts + 1):
        try:
            return func()
        except Exception:
            if attempt == attempts:
                raise
            delay = 2 ** (attempt - 1)
            logger.warning("%s falló (intento %d/%d); reintento en %ds", operation, attempt, attempts, delay)
            time.sleep(delay)
    raise RuntimeError("unreachable")
