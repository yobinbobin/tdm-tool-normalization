"""Локальная рабочая оболочка; не предназначена для размещения в интернете."""
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from tdm import intake

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "workspace.sqlite3"


def create_app(db_path=DEFAULT_DB):
    @asynccontextmanager
    async def lifespan(app):
        intake.initialize(db_path)
        yield

    app = FastAPI(title="TDM Workspace", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.get("/")
    def home():
        return FileResponse(ROOT / "ui" / "workspace.html", media_type="text/html")

    @app.get("/assets/workspace.js")
    def js():
        return FileResponse(ROOT / "ui" / "workspace.js", media_type="application/javascript")

    @app.get("/assets/workspace.css")
    def css():
        return FileResponse(ROOT / "ui" / "workspace.css", media_type="text/css")

    @app.get("/review")
    def review():
        path = ROOT / "build" / "TDM_review.html"
        if not path.exists():
            return HTMLResponse("<p>Сначала выполните python scripts/build_demo.py</p>", status_code=503)
        return FileResponse(path, media_type="text/html")

    @app.get("/api/state")
    def state():
        return intake.state(db_path)

    @app.get("/api/imports/{import_id}")
    def details(import_id: int):
        result = intake.get_import(db_path, import_id)
        if result is None:
            raise HTTPException(404, "Загрузка не найдена.")
        return result

    @app.get("/api/imports/{import_id}/original")
    def original(import_id: int):
        result = intake.get_original(db_path, import_id)
        if result is None:
            raise HTTPException(404, "Загрузка не найдена.")
        name, data = result
        return Response(data, media_type="application/octet-stream",
                        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe="")})

    def receive(request, source, scope, file, save):
        if request.headers.get("X-TDM-Local") != "1":
            raise HTTPException(403, "Требуется запрос из локального интерфейса.")
        try:
            data = file.file.read(intake.MAX_BYTES + 1)
            action = intake.accept if save else intake.preview
            return action(db_path, source, scope, file.filename or "", data)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/preview")
    def preview(request: Request, source: str = Form(...), scope: str = Form(...), file: UploadFile = File(...)):
        return receive(request, source, scope, file, False)

    @app.post("/api/imports")
    def accept(request: Request, source: str = Form(...), scope: str = Form(...), file: UploadFile = File(...)):
        return receive(request, source, scope, file, True)

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
