import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

env_file = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(env_file)

engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True, hide_parameters=True)

class Base(DeclarativeBase):
    pass


SessionLocal = sessionmaker(bind=engine)


def get_db():
    with SessionLocal() as session:
        yield session
