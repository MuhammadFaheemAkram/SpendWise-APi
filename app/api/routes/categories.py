"""
Category endpoints (all under /api/v1):

    GET    /categories              list (optional ?type=INCOME|EXPENSE)
    POST   /categories              create                  -> 201
    GET    /categories/{id}         one category
    PATCH  /categories/{id}         partial update (not `type`)
    DELETE /categories/{id}         delete                  -> 204

These are plain `def` endpoints: FastAPI runs each request in a worker thread,
so several users are served at the same time.

Categories are a small, bounded list, so no pagination here
(transactions get pagination in Phase 3).

AUTH (Phase 2): every endpoint here needs `Authorization: Bearer <token>`.
The service dependency requires the current user, so a missing or invalid
token answers 401 before any of this code runs, and only the logged-in
user's categories are ever visible.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import CategoryServiceDep
from app.models import CategoryType
from app.schemas import CategoryCreate, CategoryResponse, CategoryUpdate

router = APIRouter(prefix="/categories", tags=["Categories"])


@router.get("", response_model=list[CategoryResponse])
def list_categories(
    service: CategoryServiceDep,
    category_type: Annotated[
        CategoryType | None,
        # alias="type": the URL uses ?type=EXPENSE, but `type` is a Python
        # built-in name, so the variable is called category_type.
        Query(alias="type", description="Only INCOME or only EXPENSE categories."),
    ] = None,
):
    return service.list_categories(category_type)


@router.post("", response_model=CategoryResponse, status_code=status.HTTP_201_CREATED)
def create_category(category_in: CategoryCreate, service: CategoryServiceDep):
    """Create a custom category. **409** if the same name already exists for that type."""
    return service.create_category(category_in)


# `category_id: uuid.UUID` -> FastAPI rejects anything that isn't a UUID with 422.
@router.get("/{category_id}", response_model=CategoryResponse)
def get_category(category_id: uuid.UUID, service: CategoryServiceDep):
    return service.get_category(category_id)


@router.patch("/{category_id}", response_model=CategoryResponse)
def update_category(category_id: uuid.UUID, category_in: CategoryUpdate, service: CategoryServiceDep):
    """Change name, icon or color. The type is fixed after creation."""
    return service.update_category(category_id, category_in)


@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(category_id: uuid.UUID, service: CategoryServiceDep):
    service.delete_category(category_id)
