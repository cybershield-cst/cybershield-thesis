from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

db_url = (
    settings.database_url.get_secret_value()
    if hasattr(settings.database_url, "get_secret_value")
    else str(settings.database_url)
)
engine = create_engine(db_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
