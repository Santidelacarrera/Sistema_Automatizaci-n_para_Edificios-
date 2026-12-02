from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

_db_url = settings.database_url
if _db_url.startswith("postgres://"):
    _db_url = "postgresql://" + _db_url[len("postgres://"):]
_sqlite = _db_url.startswith("sqlite")
# Base remota (p. ej. Supabase): pool_pre_ping descarta conexiones caídas y timeouts evitan colgar la API.
_args = {"check_same_thread": False} if _sqlite else {"connect_timeout": 10, "options": "-c statement_timeout=15000 -c lock_timeout=5000"}
_pool = {} if _sqlite else {"pool_size": settings.db_pool_size, "max_overflow": settings.db_max_overflow,
                                 "pool_timeout": settings.db_pool_timeout}
engine = create_engine(_db_url, connect_args=_args, pool_pre_ping=True, pool_recycle=300, **_pool)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
