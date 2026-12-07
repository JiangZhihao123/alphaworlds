"""Process-local SQLAlchemy pool. App, worker and migrator use different roles."""

import os
from functools import lru_cache

from sqlalchemy import Engine, create_engine


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return create_engine(
        os.environ["DATABASE_URL"], pool_pre_ping=True, pool_size=3, max_overflow=2,
        pool_timeout=10, hide_parameters=True,
    )
