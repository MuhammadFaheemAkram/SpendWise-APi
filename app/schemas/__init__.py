"""Pydantic schemas: the shape of JSON request and response bodies."""

from app.schemas.account import AccountCreate, AccountResponse, AccountUpdate
from app.schemas.budget import BudgetCreate, BudgetFilters, BudgetResponse, BudgetUpdate
from app.schemas.auth import RefreshRequest, TokenResponse, UserRegister, UserResponse, UserUpdate
from app.schemas.category import CategoryCreate, CategoryResponse, CategoryUpdate
from app.schemas.health import HealthResponse
from app.schemas.recurring import RecurringCreate, RecurringResponse, RecurringUpdate, RunResultResponse
from app.schemas.report import (
    CategorySpending,
    DashboardResponse,
    MonthlyReportResponse,
    MonthTotals,
    ReportFilters,
    TrendFilters,
    TrendResponse,
)
from app.schemas.transaction import (
    TransactionCreate,
    TransactionFilters,
    TransactionListResponse,
    TransactionMatchFilters,
    TransactionResponse,
    TransactionUpdate,
)

__all__ = [
    "AccountCreate",
    "AccountResponse",
    "AccountUpdate",
    "BudgetCreate",
    "BudgetFilters",
    "BudgetResponse",
    "BudgetUpdate",
    "CategoryCreate",
    "CategorySpending",
    "CategoryResponse",
    "CategoryUpdate",
    "DashboardResponse",
    "HealthResponse",
    "MonthTotals",
    "MonthlyReportResponse",
    "RecurringCreate",
    "RefreshRequest",
    "RecurringResponse",
    "RecurringUpdate",
    "ReportFilters",
    "RunResultResponse",
    "TokenResponse",
    "TransactionCreate",
    "TransactionFilters",
    "TransactionListResponse",
    "TransactionMatchFilters",
    "TransactionResponse",
    "TransactionUpdate",
    "TrendFilters",
    "TrendResponse",
    "UserRegister",
    "UserResponse",
    "UserUpdate",
]
