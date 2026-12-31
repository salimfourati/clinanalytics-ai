"""FastAPI local — réutilise le pipeline de phases 1–6, sans accès admin."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.app.api.schemas import (
    ChatRequest, ChatResponse, HealthResponse, SessionRef, SessionResponse,
)
from backend.app.api.service import Runtime, build_runtime
from backend.app.config import ROOT

ALLOWED_ORIGINS = {
    "http://127.0.0.1:5173", "http://localhost:5173",
    "http://127.0.0.1:8000", "http://localhost:8000",
    "http://127.0.0.1:4173", "http://localhost:4173",
}


def create_app(runtime_factory=build_runtime, *, serve_frontend=True):
    @asynccontextmanager
    async def lifespan(application):
        try:
            runtime = runtime_factory()
        except Exception as exc:
            # The original exception may contain credentials: suppress its payload.
            raise RuntimeError(f"Initialisation ClinAnalytics impossible ({type(exc).__name__}). Vérifiez les permissions, la configuration et l'index RAG.") from None
        application.state.runtime = runtime
        try:
            yield
        finally:
            runtime.close()

    app = FastAPI(title="ClinAnalytics AI", version="0.7.0",
                  description="Exploration de données FHIR synthétiques, API locale.", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def local_request_guard(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if origin is not None and origin not in ALLOWED_ORIGINS:
                return JSONResponse({"detail": "Origine non autorisée."}, status_code=403,
                                    headers={"Cache-Control": "no-store"})
            if request.method == "POST" and request.url.path != "/api/v1/sessions":
                if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
                    return JSONResponse({"detail": "Une requête JSON est requise."}, status_code=415,
                                        headers={"Cache-Control": "no-store"})
            length = request.headers.get("content-length")
            if length is not None and (not length.isdecimal() or int(length) > 24_000):
                return JSONResponse({"detail": "Requête trop volumineuse."}, status_code=413,
                                    headers={"Cache-Control": "no-store"})
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _exc):
        # Never echo the original prompt or request payload in the validation response.
        return JSONResponse({"detail": "Requête invalide. Vérifiez la question et la session."}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected_error(_request, _exc):
        return JSONResponse({"detail": "Erreur interne. Aucun résultat fiable."}, status_code=500,
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/v1/health", response_model=HealthResponse)
    def health():
        # Indicates completed startup, not a live Gemini quota/availability check.
        return HealthResponse(status="ready")

    @app.post("/api/v1/sessions", response_model=SessionResponse, status_code=201)
    def sessions(request: Request):
        runtime: Runtime = request.app.state.runtime
        return runtime.create_session()

    @app.post("/api/v1/sessions/close", status_code=204)
    def close_session(payload: SessionRef, request: Request):
        request.app.state.runtime.close_session(payload.session_id)
        return Response(status_code=204)

    @app.post("/api/v1/chat", response_model=ChatResponse)
    def chat(payload: ChatRequest, request: Request):
        return request.app.state.runtime.chat(payload)

    # Optional local build: same-origin web interface (no CORS/second process).
    dist = ROOT / "frontend" / "dist"
    if serve_frontend and (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


app = create_app()
