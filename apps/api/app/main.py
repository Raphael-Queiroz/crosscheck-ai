import logging
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.db import ping

logger = logging.getLogger(__name__)

app = FastAPI(title="API")


class HealthResponse(BaseModel):
    status: Literal["ok", "error"]
    database: Literal["ok", "unavailable"]


@app.get("/health", responses={503: {"model": HealthResponse}})
def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    try:
        ping(settings.database_url)
    except psycopg.Error:
        # The details go to the logs only, never to the response.
        logger.exception("Database health check failed")
        body = HealthResponse(status="error", database="unavailable")
        return JSONResponse(status_code=503, content=body.model_dump())
    return HealthResponse(status="ok", database="ok")
