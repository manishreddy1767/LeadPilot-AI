from collections import deque
from contextlib import asynccontextmanager
from math import ceil
from time import monotonic

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from src.database import create_db_engine, init_db
from src.models.webhooks import InstagramBatch, InstagramSubmission, Submission
from src.services.ingestion import EventConflict, ingest
from src.utils.audit import audit


def create_app(database_url: str | None = None, *, limit_per_minute: int = 60) -> FastAPI:
    if limit_per_minute < 1:
        raise ValueError("Expected a positive rate limit")
    requests = deque()

    @asynccontextmanager
    async def lifespan(app):
        engine = create_db_engine(database_url)
        try:
            app.state.sessions = init_db(engine)
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="LeadPilot-AI", lifespan=lifespan)

    @app.middleware("http")
    async def rate_limit(request, call_next):
        # Per-worker sliding window. No await between checking and consuming capacity.
        if request.method == "POST" and request.url.path.startswith("/webhooks/"):
            now = monotonic()
            while requests and requests[0] <= now - 60:
                requests.popleft()
            if len(requests) >= limit_per_minute:
                audit("error", stage="webhook", code="rate_limit")
                return JSONResponse({"detail": "Too many requests"}, status_code=429,
                                    headers={"Retry-After": str(ceil(requests[0] + 60 - now))})
            requests.append(now)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def invalid_payload(request, exc):
        audit("error", stage="webhook", code="invalid_input")
        # FastAPI's default validation errors can echo submitted contact data.
        return JSONResponse({"detail": "Invalid webhook payload"}, status_code=422)

    def receive(source, items):
        try:
            with app.state.sessions.begin() as db:
                return [ingest(db, source, item) for item in items]
        except EventConflict:
            raise HTTPException(409, "Event ID already used for different data") from None
        except SQLAlchemyError:
            audit("error", stage="webhook", code="database")
            raise HTTPException(503, "CRM unavailable", headers={"Retry-After": "5"}) from None

    @app.post("/webhooks/website")
    def website(payload: Submission):
        return receive("website", [payload])[0]

    @app.post("/webhooks/instagram")
    def instagram(payload: InstagramSubmission | InstagramBatch):
        if isinstance(payload, InstagramBatch):
            if sum(len(entry.messaging) for entry in payload.entry) > 50:
                audit("error", stage="webhook", code="batch_limit")
                raise HTTPException(413, "Too many deliveries")
            return {"results": receive("instagram", payload.submissions())}
        return receive("instagram", [payload])[0]

    return app


app = create_app()
