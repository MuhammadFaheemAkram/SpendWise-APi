"""
FastAPI dependencies (dependency injection).

Chain for every request:
    get_db()  ->  Session  ->  get_category_service(db)  ->  endpoint

Android analogy: Hilt @Provides functions.
"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services import AccountService, CategoryService

# "A SQLAlchemy Session, created by get_db()".
DbSession = Annotated[Session, Depends(get_db)]


def get_category_service(db: DbSession) -> CategoryService:
    return CategoryService(db)


def get_account_service(db: DbSession) -> AccountService:
    return AccountService(db)


CategoryServiceDep = Annotated[CategoryService, Depends(get_category_service)]
AccountServiceDep = Annotated[AccountService, Depends(get_account_service)]
