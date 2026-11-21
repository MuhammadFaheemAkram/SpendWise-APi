"""GET /health - is the API up, and can it reach PostgreSQL?"""

from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import DbSession
from app.schemas import HealthResponse

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse)
def health_check(db: DbSession):
    try:
        db.execute(text("SELECT 1"))
        database_status = "ok"
    except Exception:
        database_status = "unavailable"
    return HealthResponse(status="ok", database=database_status)
