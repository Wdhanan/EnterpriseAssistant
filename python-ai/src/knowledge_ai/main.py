from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from knowledge_ai.routers.answers import router as answers_router
from knowledge_ai.routers.documents import router as documents_router
from knowledge_ai.routers.search import router as search_router

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="Enterprise AI Knowledge Assistant",
    version="0.1.0",
)
app.mount(
    "/static",
    StaticFiles(directory=STATIC_DIR),
    name="static",
)
app.include_router(documents_router)
app.include_router(search_router)
app.include_router(answers_router)


@app.get("/", include_in_schema=False)
def frontend() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
