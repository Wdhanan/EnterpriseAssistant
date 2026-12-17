import subprocess
import time

import uvicorn
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from knowledge_ai.config import settings


def wait_for_database() -> None:
    engine = create_engine(settings.database_url)
    for attempt in range(60):
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            engine.dispose()
            return
        except OperationalError:
            engine.dispose()
            if attempt == 59:
                raise
            time.sleep(2)
    raise RuntimeError("Database did not become ready.")


def run_migrations() -> None:
    subprocess.run(
        ["alembic", "-c", "/app/alembic.ini", "upgrade", "head"],
        cwd="/app",
        check=True,
    )


def main() -> None:
    wait_for_database()
    run_migrations()
    uvicorn.run(
        "knowledge_ai.main:app",
        host="0.0.0.0",
        port=8000,
    )


if __name__ == "__main__":
    main()
