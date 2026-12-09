import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase

load_dotenv()
engine = create_engine(os.getenv("DATABASE_URL"), pool_pre_ping=True, pool_recycle=300)
SessionLocal = sessionmaker(bind=engine)

class Base(DeclarativeBase):
    pass

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def init_db():
    import models  # registers the tables
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)
    with engine.begin() as conn:  # add new columns to tables made before the quality module existed
        conn.execute(text("ALTER TABLE requirements ADD COLUMN IF NOT EXISTS issues JSON DEFAULT '[]'"))
        conn.execute(text("ALTER TABLE requirements ADD COLUMN IF NOT EXISTS checked_at TIMESTAMPTZ"))