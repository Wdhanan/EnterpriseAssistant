from time import perf_counter
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from starlette.middleware.base import RequestResponseEndpoint

from knowledge_ai.config import settings

from knowledge_ai.routers.answers import router as answers_router
from knowledge_ai.routers.documents import router as documents_router
from knowledge_ai.routers.search import router as search_router

STATIC_DIR = Path(__file__).parent / "static"
METRICS_REGISTRY = CollectorRegistry()
HTTP_REQUESTS = Counter(
    "knowledge_ai_http_requests_total",
    "HTTP requests served by the knowledge assistant.",
    ("method", "route", "status_code"),
    registry=METRICS_REGISTRY,
)
HTTP_REQUEST_DURATION = Histogram(
    "knowledge_ai_http_request_duration_seconds",
    "HTTP request duration in seconds.",
    ("method", "route"),
    registry=METRICS_REGISTRY,
)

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


@app.middleware("http")
async def require_demo_authentication(
    request: Request,
    call_next: RequestResponseEndpoint,
) -> Response:
    if not settings.app_auth_username or not settings.app_auth_password:
        return await call_next(request)
    if request.url.path == "/health":
        return await call_next(request)

    credentials = request.headers.get("Authorization")
    expected = (
        f"{settings.app_auth_username}:{settings.app_auth_password}"
    )
    import base64

    authorized = False
    if credentials and credentials.lower().startswith("basic "):
        try:
            supplied = base64.b64decode(
                credentials.split(" ", 1)[1],
                validate=True,
            ).decode("utf-8")
            authorized = supplied == expected
        except (UnicodeDecodeError, ValueError):
            authorized = False

    if not authorized:
        return Response(
            content="Authentication required.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"WWW-Authenticate": 'Basic realm="Enterprise Assistant"'},
        )

    return await call_next(request)


@app.middleware("http")
async def record_http_metrics(
    request: Request,
    call_next: RequestResponseEndpoint,
) -> Response:
    if request.url.path == "/metrics":
        return await call_next(request)

    started_at = perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        route = request.scope.get("route")
        route_name = getattr(route, "path", "unmatched")
        elapsed = perf_counter() - started_at
        HTTP_REQUESTS.labels(
            request.method,
            route_name,
            str(status_code),
        ).inc()
        HTTP_REQUEST_DURATION.labels(request.method, route_name).observe(elapsed)


@app.get("/", include_in_schema=False)
def frontend() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    return Response(
        content=generate_latest(METRICS_REGISTRY),
        headers={"Content-Type": CONTENT_TYPE_LATEST},
    )
