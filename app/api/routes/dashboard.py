"""
Dashboard endpoint (under /api/v1, needs login):

    GET /dashboard?month=2026-11&currency=EUR

Everything the Android Dashboard screen shows, in ONE request: this month's
income, expenses, net balance, budget totals, spending per category and the
5 latest transactions. Today the app builds this itself from every
transaction it has stored (FinanceAggregation.buildDashboardSummary).
"""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import ReportServiceDep
from app.schemas import DashboardResponse, ReportFilters

router = APIRouter(prefix="/dashboard", tags=["Dashboard and reports"])


@router.get("", response_model=DashboardResponse)
def get_dashboard(filters: Annotated[ReportFilters, Query()], service: ReportServiceDep):
    """
    This month's summary (or `?month=YYYY-MM`), using your time zone
    (GET/PATCH /settings). Only accounts in `currency` are counted
    (default: your currency setting).
    """
    return service.dashboard(filters.month, filters.currency)
