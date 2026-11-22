"""
Report endpoints (under /api/v1, need login):

    GET /reports/monthly?month=2026-11&currency=EUR        one month in detail
    GET /reports/trend?months=6&endMonth=2026-11            income vs expense per month

Months start at midnight in YOUR time zone, on YOUR budget start day (GET/PATCH /settings).
"""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import ReportServiceDep
from app.schemas import MonthlyReportResponse, ReportFilters, TrendFilters, TrendResponse

router = APIRouter(prefix="/reports", tags=["Dashboard and reports"])


@router.get("/monthly", response_model=MonthlyReportResponse)
def get_monthly_report(filters: Annotated[ReportFilters, Query()], service: ReportServiceDep):
    """Totals, spending per category, top category and the largest transaction of one month."""
    return service.monthly_report(filters.month, filters.currency)


@router.get("/trend", response_model=TrendResponse)
def get_trend(filters: Annotated[TrendFilters, Query()], service: ReportServiceDep):
    """
    Income, expenses and net for the last `months` months (oldest first).
    Months without transactions are included with zeros, so a chart has no gaps.
    """
    return service.trend(filters.end_month, filters.months, filters.currency)
