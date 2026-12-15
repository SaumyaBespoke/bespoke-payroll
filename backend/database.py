import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine

env_file = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(env_file)

engine = create_engine(os.environ["DATABASE_URL"])