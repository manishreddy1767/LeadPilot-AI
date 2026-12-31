from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from src.database import create_db_engine, init_db
from src.models.webhooks import InstagramBatch, InstagramSubmission, Submission
from src.services.ingestion import EventConflict, ingest


def create_app(database_url: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        engine = create_db_engine(database_url)
        try:
            app.state.sessions = init_db(engine)
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="LeadPilot-AI", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def invalid_payload(request, exc):
        # FastAPI's default validation errors can echo submitted contact data.
        return JSONResponse({"detail": "Invalid webhook payload"}, status_code=422)

    def receive(source, items):
        try:
            with app.state.sessions.begin() as db:
                return [ingest(db, source, item) for item in items]
        except EventConflict:
            raise HTTPException(409, "Event ID already used for different data") from None
        except SQLAlchemyError:
            raise HTTPException(503, "CRM unavailable", headers={"Retry-After": "5"}) from None

    @app.post("/webhooks/website")
    def website(payload: Submission):
        return receive("website", [payload])[0]

    @app.post("/webhooks/instagram")
    def instagram(payload: InstagramSubmission | InstagramBatch):
        if isinstance(payload, InstagramBatch):
            return {"results": receive("instagram", payload.submissions())}
        return receive("instagram", [payload])[0]

    return app


app = create_app()
