from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from common.db.session import close_db, init_db
from common.inference import InferenceClient
from common.storage.s3 import s3_storage
from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from api.routers import chat, corpus, health, hypotheses, reports, topics

_DEMO_DIR = Path(__file__).resolve().parent / "static" / "demo"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await init_db()
    await s3_storage.ensure_bucket()
    async with InferenceClient() as inference_client:
        app.state.inference_client = inference_client
        try:
            yield
        finally:
            app.state.inference_client = None
    await close_db()


app = FastAPI(
    title="Metallurgy R&D Hypothesis Assistant API",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(health.router)
app.include_router(topics.router, prefix="/api/v1")
app.include_router(corpus.router, prefix="/api/v1")
app.include_router(chat.router, prefix="/api/v1")
app.include_router(hypotheses.router, prefix="/api/v1")
app.include_router(reports.router, prefix="/api/v1")

if _DEMO_DIR.is_dir():
    app.mount("/demo/assets", StaticFiles(directory=str(_DEMO_DIR)), name="demo-assets")

    @app.get("/", include_in_schema=False)
    async def demo_root_redirect() -> RedirectResponse:
        return RedirectResponse(url="/demo")

    @app.get("/demo", include_in_schema=False)
    async def demo_page() -> FileResponse:
        return FileResponse(_DEMO_DIR / "index.html")
