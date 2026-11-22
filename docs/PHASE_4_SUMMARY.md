# Phase 4: Budgets and Account Balances

## Phase Goal

Show the two numbers a finance app is judged on, both always correct:

- **Account balance:** how much money is in each account right now.
- **Budget progress:** how much of this month's limit for a category is already spent.

Both are **derived** from transactions on every read, never stored, so they can't go stale. That fixes the Android app's stored `spentAmount`, which nothing ever updates.

## What Was Implemented

**Account balances**
- Every account response now has `income`, `expenses` and `balance` (= `openingBalance + income - expenses`).
- One SQL query for the whole list: `LEFT OUTER JOIN` + `SUM(...) FILTER (WHERE ...)` + `GROUP BY` + `COALESCE`.

**Budgets**
- `budgets` table: `category_id`, `month` (a `DATE`, always the 1st), `limit_amount` (`NUMERIC(12,2)`, `CHECK > 0`) and `currency`. There is **no** spent column.
- `UNIQUE (user_id, month, category_id)`: one budget per category per month. The column order is chosen so the index also serves the monthly list.
- CRUD at `/api/v1/budgets`. The list endpoint, `GET /budgets?month=2026-11`, returns the most-used budgets first (the Android order).
- Each response calculates `spent`, `remaining`, `progress` (a ratio: 0.25 = 25 %) and `isOverBudget`.
- **Spent** counts only transactions that are:
  - EXPENSE;
  - in the same category;
  - inside the month (half-open range, UTC);
  - in accounts with the budget's currency.
- Rules:
  - 422: the category must be yours and an EXPENSE category, and the month must be `YYYY-MM`.
  - 409: a second budget for the same category and month.
  - 404: another user's budget.
- Deleting a category deletes its budgets (`ON DELETE CASCADE`). A category with transactions still can't be deleted (409, Phase 3).

**Shared pieces**
- `app/core/months.py`: parse `"2026-11"`, roll December over to January, and build a month's UTC range.
- `MonthKey` (a reusable Pydantic type): `"2026-11"` in JSON, `date(2026, 11, 1)` in Python and PostgreSQL.
- `PositiveMoney` moved to `schemas/common.py` (used by transactions and budgets).

**Other**
- The demo seed adds the Android app's 4 demo budgets for the current month.
- 98 tests (35 new).

## Backend Concepts Demonstrated

- Stored vs derived values, and why stored copies go stale
- Aggregation: `SUM`, `GROUP BY`, `LEFT OUTER JOIN` vs inner join, `COALESCE`, PostgreSQL `FILTER`
- Subquery first, then join (`.subquery()`)
- Composite unique constraints, and how column order decides which queries the index serves
- Choosing `CASCADE` vs `NO ACTION` per relationship (plan vs history)
- Storing months as `DATE` with a `CHECK`; custom Pydantic types (`BeforeValidator`, `PlainSerializer`, `WithJsonSchema`)
- Never adding different currencies together
- SQLAlchemy's identity map, and `refresh()` after `commit()`
- Circular imports, and `TYPE_CHECKING`-only imports

## Data Flow

```text
GET /api/v1/budgets?month=2026-11
  -> get_current_user (token)                            -> User
  -> BudgetFilters: "2026-11" -> date(2026, 11, 1)       (422 if not YYYY-MM)
  -> BudgetService.list_budgets(month)
       -> BudgetRepository.list_progress(user_id, month)
            month_range_utc -> [2026-11-01 00:00Z, 2026-12-01 00:00Z)
            subquery: SUM(amount) of this month's EXPENSE transactions
                      GROUP BY category_id, account currency
            SELECT budgets LEFT JOIN subquery ON same category AND same currency
            ORDER BY spent / limit DESC, id
       -> BudgetProgress(budget, spent) -> remaining, progress, is_over_budget
  -> BudgetResponse.from_progress(...) -> [{"month": "2026-11", "limitAmount": "600.00",
                                            "spent": "84.20", "progress": 0.1403, ...}]

GET /api/v1/accounts
  -> AccountRepository.list_balances(user_id)    ONE query (LEFT JOIN + SUM + GROUP BY)
  -> AccountBalance(account, income, expenses).balance
  -> [{"name": "Bank", "openingBalance": "3700.00", "income": "6200.00",
       "expenses": "1200.00", "balance": "8700.00", ...}]
```

## Important Files

- `app/models/budget.py`: the table, and why it has no spent column, the column order, and CASCADE
- `alembic/versions/*_add_budgets.py`: the migration (notes at the top)
- `app/core/months.py`: month parsing and ranges, plus the time-zone limitation
- `app/schemas/common.py`: `MonthKey`, `PositiveMoney`
- `app/schemas/budget.py`, `app/schemas/account.py` (`from_balance`)
- `app/repositories/budget_repository.py`: the spent query, explained as SQL
- `app/repositories/account_repository.py`: the balance query, explained as SQL
- `app/services/budget_service.py`: the rules, and the identity-map refresh
- `app/api/routes/budgets.py`
- `tests/test_budgets.py`, `tests/test_balances.py`

## Important Classes

- `Budget`: the model (stored fields only)
- `BudgetProgress`: a budget plus `spent`, with `remaining`, `progress` and `is_over_budget` as properties
- `AccountBalance`: an account plus `income` and `expenses`, with `balance` as a property
- `BudgetRepository.list_progress()`, `AccountRepository.list_balances()`: the two aggregation queries
- `BudgetService`: ownership, EXPENSE-only, one-per-month rules
- `MonthKey`: the `"YYYY-MM"` ↔ `date` type

## API Added / Changed

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/v1/budgets?month=2026-11` | list, most used first · 422 missing/bad month |
| POST | `/api/v1/budgets` | 201 · 409 already has one that month · 422 not your / not an EXPENSE category, limit ≤ 0 |
| GET · PATCH · DELETE | `/api/v1/budgets/{id}` | 200 · 200 · 204 · 404 not yours · PATCH 409/422 like POST, 422 for read-only fields like `spent` |
| GET · POST · PATCH | `/api/v1/accounts...` | **now include** `income`, `expenses`, `balance` |
| DELETE | `/api/v1/categories/{id}` | now also deletes that category's budgets |

## Problems Found And Fixed During This Phase

1. **Money came back as `"200"` instead of `"200.00"`.** After `commit()`, the follow-up query returned the session's cached object (identity map), still holding the client's `Decimal("200")`. Fix: `db.refresh()` after commit, in the budget and account update paths.
2. **`model_dump()` turned the month into text.** `PlainSerializer` ran for Python dumps too, so SQL compared a `DATE` with a string (`operator does not exist: date = character varying`). Fix: `when_used="json"`.
3. **Circular import risk.** Schemas need `AccountBalance` and `BudgetProgress` for type hints, but repositories already import schemas. Fix: import them under `TYPE_CHECKING` only.
4. **Design choice: currency.** Summing EUR and USD spending into one budget would be wrong, so a budget has a currency, and only spending in that currency counts.

## Interview Notes

- *"Should the balance be a column?"* Not by default. A derived value stored as a column must be updated on every write path, or it drifts. Calculate it with an aggregate query, and store it only when that's proven too slow (then use a trigger or one code path, plus a reconciliation job).
- *"Why LEFT JOIN here?"* To keep accounts and budgets that have no transactions yet. An inner join silently drops them.
- *"Why COALESCE?"* `SUM` of no rows is `NULL`, and `NULL` would break the arithmetic and the JSON.
- *"How do you avoid N+1 here?"* One aggregate query for the whole list, not one `SUM` query per account or budget.
- *"Does the order of columns in a composite index matter?"* Yes. The index serves filters on its leading columns, so `(user_id, month, …)` serves "this user's budgets for this month".
- *"CASCADE or RESTRICT?"* It depends on the data: plans (budgets) can go with their parent, but history (transactions) must be protected.
- *"How do you handle multiple currencies?"* Never add them raw. Group or filter by currency, or convert with dated exchange rates.

## Learning Checklist

- [ ] Run the balance query from `AccountRepository.list_balances()` by hand in psql, then change `LEFT OUTER JOIN` to `JOIN` and see which account disappears
- [ ] Explain why `COALESCE(..., 0.00)` is needed, and why `0.00` and not `0`
- [ ] Explain why the unique constraint is `(user_id, month, category_id)` and not `(user_id, category_id, month)`
- [ ] Explain why deleting a category deletes its budgets but is blocked by its transactions
- [ ] Explain the identity-map bug and why `refresh()` fixes it
- [ ] In Swagger: log in as the demo user, call `GET /budgets?month=<this month>`, add an expense in Food, and watch `spent` change

## Future Improvements

- Phase 5: dashboard and monthly reports, and months in the **user's** time zone instead of UTC
- Phase 7: per-user settings (default currency; the Android "budget cycle start day", which is still unused)
- Later: "copy last month's budgets", an overall monthly budget, currency conversion with exchange rates, alerts at 80 % / 100 %
