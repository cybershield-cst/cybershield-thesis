from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

db_url = (
    settings.database_url.get_secret_value()
    if hasattr(settings.database_url, "get_secret_value")
    else str(settings.database_url)
)

pool_kwargs = {"pool_pre_ping": True}
if not db_url.startswith("sqlite"):
    pool_kwargs.update({
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_timeout": settings.db_pool_timeout,
        "pool_recycle": settings.db_pool_recycle,
    })

engine = create_engine(db_url, **pool_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
