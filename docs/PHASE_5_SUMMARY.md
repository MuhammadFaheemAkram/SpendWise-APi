# Phase 5: Dashboard and Reports

## Phase Goal

Move the Dashboard and Reports screens' maths from the phone to the server, using aggregate SQL (`GROUP BY`) instead of loading every transaction. A "month" must also mean the user's **local** month, not UTC's. That fixes the time-zone limitation Phase 4 left open.

## What Was Implemented

**User time zone**
- `users.time_zone`: an IANA name (`Asia/Karachi`), default `UTC`, validated against Python's zone list.
- It can be set at register (`timeZone`) or with the new `PATCH /auth/me`, which also changes `fullName`.
- Migration: one step with `server_default='UTC'` (no backfill needed).
- `month_range(month, time_zone)` builds each month in the user's zone, with daylight saving time handled by `zoneinfo`. **Budgets now use it**, which fixes the Phase 4 limitation.

**Dashboard: `GET /dashboard`**
- Covers the month's income, expenses and net balance, budget limit, budget spent and remaining budget, top category, spending per category, and the 5 latest transactions.
- Without `?month=`, it shows the **current month in the user's time zone**.

**Monthly report: `GET /reports/monthly`**
- Totals, transaction count, spending per category (amount, percentage, count, colour), top category and the largest transaction.

**Trend: `GET /reports/trend?months=6&endMonth=2026-11`**
- Income, expenses and net per month, oldest first. Months with no transactions are included as zeros, so a chart has no gaps. `months` can be 1–24.

**Every report:**
- covers **one currency** (`?currency=`, default USD);
- returns the `timeZone` and `currency` it used.

**Tests:** 127 (29 new).

## Backend Concepts Demonstrated

- `GROUP BY` a column (category) and `GROUP BY` a **calculated** value (the local month)
- `date_trunc` + `timezone()` (`AT TIME ZONE`): bucketing months in the user's zone
- Time zones as IANA names, not offsets, and daylight saving time
- Storing a per-user setting vs sending it with every request
- One query instead of N (aggregates vs a query per category or month)
- Filling gaps in grouped results (no data ≠ no row)
- Read-only services that shape a response from several queries
- Reusing an existing query (the Phase 4 budget progress) instead of writing a new one
- `server_default` for adding a NOT NULL column to a table with data

## Data Flow

```text
GET /api/v1/reports/trend?months=3&endMonth=2026-12          (user.time_zone = "Asia/Karachi")
  -> TrendFilters validated (months 1-24, endMonth YYYY-MM)
  -> ReportService.trend
       first month = Oct; range = [Oct 1 00:00+05:00, Jan 1 00:00+05:00)
       -> ReportRepository.monthly_buckets
            SELECT date_trunc('month', timezone('Asia/Karachi', occurred_at)) AS month,
                   SUM(amount) FILTER (INCOME), SUM(amount) FILTER (EXPENSE)
            ... WHERE user, currency, range  GROUP BY month ORDER BY month
            -> rows only for months that have transactions, e.g. {Oct, Dec}
       -> walk Oct, Nov, Dec: missing Nov -> zeros
  -> {"timeZone": "Asia/Karachi", "currency": "USD",
      "months": [{"month": "2026-10", ...}, {"month": "2026-11", "income": "0.00", ...}, {"month": "2026-12", ...}]}

GET /api/v1/dashboard                                         (no month)
  -> month = current month in the user's zone
  -> totals (1 query) + spending by category (1 query, GROUP BY) + recent 5 (1 query)
     + budget progress (the Phase 4 query, reused)
  -> one JSON object for the whole screen
```

## Important Files

- `app/core/months.py`: `month_range` in a time zone, `current_month`, zone validation
- `app/models/user.py` (`time_zone`), `alembic/versions/*_add_user_time_zone.py`
- `app/schemas/common.py` (`TimeZoneName`), `app/schemas/auth.py` (`UserUpdate`)
- `app/repositories/report_repository.py`: every aggregate query, with its SQL in the docstring
- `app/services/report_service.py`: dashboard, monthly report, trend (gap filling)
- `app/schemas/report.py`, `app/api/routes/dashboard.py`, `app/api/routes/reports.py`
- `tests/test_time_zones.py`, `tests/test_reports.py`

## Important Classes

- `ReportRepository`: `totals`, `spending_by_category`, `highest_transaction`, `recent_transactions`, `monthly_buckets`
- `Totals`, `CategoryTotal`, `MonthBucket`: plain dataclasses for query results
- `ReportService`: shapes `DashboardResponse`, `MonthlyReportResponse`, `TrendResponse`
- `ReportFilters`, `TrendFilters`: query-string models
- `TimeZoneName`: a reusable validated type

## API Added / Changed

| Method | Path | Result |
| --- | --- | --- |
| PATCH | `/api/v1/auth/me` | change `fullName` / `timeZone` · 422 unknown zone or other fields |
| POST | `/api/v1/auth/register` | now accepts `timeZone` (default `UTC`); every user response includes it |
| GET | `/api/v1/dashboard` | `?month=&currency=` · whole Dashboard screen in one response |
| GET | `/api/v1/reports/monthly` | `?month=&currency=` · totals, per-category spending, top category, largest transaction |
| GET | `/api/v1/reports/trend` | `?months=1-24&endMonth=&currency=` · per-month totals, gaps filled |
| GET | `/api/v1/budgets...` | `spent` now uses the user's time zone for month boundaries |

## Problems Found And Fixed During This Phase

1. **Phase 4's UTC months.** Budgets counted a 01:00 Dec 1 purchase in Karachi towards November. Month ranges now come from the user's time zone, and tests prove it for budgets, reports and the trend.
2. **A wrong assumption, caught before it reached the docs.** I first wrote the trend query with a subquery, believing PostgreSQL would reject the same time-zone expression in both `SELECT` and `GROUP BY`. A quick experiment showed it works (SQLAlchemy reuses one named parameter), so the query is the simpler direct `GROUP BY` and the docstring states only what was verified.
3. **Design choice: "remaining budget".** The Android app subtracts *all* expenses from the budget total, so unbudgeted spending (e.g. Health) shrinks the remaining budget. The API counts only spending in budgeted categories, and returns `budgetSpent` so the app can show both.

## Interview Notes

- *"How do you group by month for users in different time zones?"* Store UTC moments. Convert to the user's zone in the query (`AT TIME ZONE`), then `date_trunc('month', ...)`. Never truncate in UTC and convert afterwards.
- *"Offset or zone name?"* A zone name: offsets change with daylight saving time, and a name knows the rules.
- *"Where do you keep the user's time zone?"* On the user record. Jobs without a request (reminders, recurring transactions) need it too. The client updates it when the device zone changes.
- *"Your chart is missing months. Why?"* `GROUP BY` returns only groups that have rows. Fill the gaps with `generate_series` + `LEFT JOIN`, or in application code.
- *"Why aggregate in SQL and not in the app?"* Less data over the network, the database uses indexes, one consistent answer for every client, and it scales to years of history.
- *"N+1?"* One `GROUP BY` instead of a query per category or per month.

## Learning Checklist

- [ ] Run the `monthly_buckets` SQL in psql with and without `timezone(...)` for a transaction at `2026-11-30 20:00Z`, and see the month change
- [ ] Explain why `America/New_York` is safer than `-05:00`
- [ ] Explain why `server_default` was enough for `users.time_zone` but not for Phase 2's `user_id`
- [ ] Explain how the trend fills empty months, and how `generate_series` could do it in SQL instead
- [ ] In Swagger: `PATCH /auth/me` with your zone, then compare `GET /reports/trend` before and after for a late-evening transaction
- [ ] Count the SQL queries one `GET /dashboard` makes (`SQL_ECHO=true`), and say which would become N queries if written naively

## Future Improvements

- Phase 6: recurring transactions, generated by a scheduler at the user's **local** midnight (that's why the zone is stored on the user)
- Phase 7: a per-user default currency instead of `?currency=USD`; CSV export of a report
- Later: currency conversion for an "all accounts" total, year-over-year comparison, caching reports for closed months (they can still change if old transactions are edited, so cache invalidation would be needed)
