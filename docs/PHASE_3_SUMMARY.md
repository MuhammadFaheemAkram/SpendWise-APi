# Phase 3 — Transactions

## Phase Goal

Add the core of a finance app: income and expense transactions, owned by a user, linked to a category and an account. Move filtering, search, sorting and pagination from the Android app's memory into the database, and protect categories/accounts that transactions still use.

## What Was Implemented

- `transactions` table: title, amount (`NUMERIC(12,2)`, `CHECK amount > 0`), type (`transaction_type` enum), `occurred_at` (TIMESTAMPTZ), optional note, `user_id` / `category_id` / `account_id` foreign keys
- Indexes: `category_id`, `account_id` (PostgreSQL doesn't index foreign keys itself) and a composite `(user_id, occurred_at)` for "my latest transactions"
- CRUD at `/api/v1/transactions` (all require login, all scoped to the user)
- Cross-table rules (422): category and account must be yours, and the type must match the category's type (an EXPENSE can't be filed under "Salary")
- `GET /transactions` filters: `type`, `categoryId`, `accountId`, `dateFrom` / `dateTo` (half-open range), `search` (title + note, case-insensitive, `%`/`_` escaped), `sort` (NEWEST / OLDEST / HIGHEST_AMOUNT / LOWEST_AMOUNT), `limit` / `offset`, and a `total` count
- Query parameters collected in one Pydantic model (`TransactionFilters`) with cross-field validation (`dateFrom < dateTo`)
- "In use" protection (409): categories and accounts used by transactions can't be deleted; an account's currency can't change once it has transactions
- `currency` on each transaction comes from its account (not stored twice)
- Every connection uses the **UTC** time zone, so API times are always returned as `...Z`
- Demo seed adds the Android app's 5 demo transactions (dated in the current month)
- 63 tests (23 new)

## Backend Concepts Demonstrated

- Server-side filtering, search, sorting and pagination (vs. filtering in the app)
- Pydantic models for query parameters (`Annotated[Model, Query()]`) and `model_validator`
- Sort whitelists and stable ordering (tie-breaker column)
- `LIKE` / `ILIKE` wildcard escaping
- Half-open date ranges `[from, to)`
- Composite indexes, and why foreign keys need their own indexes
- Foreign key delete rules: `CASCADE` vs `NO ACTION` vs `RESTRICT`, and *when* each is checked
- Validating every id from the client against the owner, not only the id in the URL
- Choosing between 404, 409 and 422
- Time zones: `TIMESTAMPTZ`, aware datetimes, UTC connections

## Data Flow

```text
GET /api/v1/transactions?type=EXPENSE&dateFrom=2026-11-01T00:00:00Z&dateTo=2026-12-01T00:00:00Z&sort=HIGHEST_AMOUNT
  -> get_current_user (token)                           -> User
  -> TransactionFilters filled + validated from the query string (422 if bad)
  -> TransactionService.list_transactions(filters)
       -> TransactionRepository._conditions(user_id, filters)   built ONCE
       -> list:  SELECT ... WHERE user_id=? AND type='EXPENSE' AND occurred_at >= ? AND occurred_at < ?
                 ORDER BY amount DESC, occurred_at DESC, id DESC LIMIT 20 OFFSET 0
       -> count: SELECT count(id) WHERE <same conditions>
       -> accounts for the page loaded in ONE extra query (selectin), for `currency`
  -> {"items": [...], "total": 3, "limit": 20, "offset": 0}

POST /api/v1/transactions {"type":"EXPENSE","categoryId":<Salary>, ...}
  -> _get_own_category(categoryId)    not yours / unknown -> 422
  -> _get_own_account(accountId)      not yours / unknown -> 422
  -> type matches category type?      no -> 422 "An EXPENSE transaction can't use the INCOME category 'Salary'."
  -> INSERT, COMMIT -> 201
```

## Important Files

- `app/models/transaction.py`: the table, indexes, and the explanation of the foreign key delete rules
- `alembic/versions/*_add_transactions.py`: the migration (notes at the top)
- `app/schemas/transaction.py`: create/update/response schemas and `TransactionFilters`
- `app/repositories/transaction_repository.py`: filters, search escaping, sort whitelist, count
- `app/services/transaction_service.py`: ownership and type-matching rules
- `app/services/category_service.py`, `account_service.py`: the new "in use" rules
- `app/api/routes/transactions.py`: endpoints and the Android filter mapping
- `app/core/database.py`: `create_db_engine` with the UTC setting
- `tests/test_transactions.py`

## Important Classes

- `Transaction`: the model; `currency` is a property read from its account
- `TransactionFilters`: the query-string model
- `TransactionRepository`: `_conditions()` shared by list and count; `SORT_ORDER`
- `TransactionService`: `_get_own_category`, `_get_own_account`, `_ensure_type_matches_category`
- `BusinessRuleError`: the new 422 error for rules that need the database

## API Added

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/v1/transactions` | page `{items, total, limit, offset}` · 422 bad filter |
| POST | `/api/v1/transactions` | 201 · 422 bad field / not your category or account / type mismatch |
| GET · PATCH · DELETE | `/api/v1/transactions/{id}` | 200 · 200 · 204 · 404 not yours / unknown |
| DELETE | `/api/v1/categories/{id}`, `/api/v1/accounts/{id}` | **now 409** while used by transactions |
| PATCH | `/api/v1/accounts/{id}` | **now 409** when changing the currency of a used account |

## Problems Found And Fixed During This Phase

1. **Times came back in the server's time zone.** `12:00Z` was returned as `17:00+05:00` (same moment, but output depended on the server machine). All connections now use UTC (`options=-c timezone=UTC`), shared with the tests through `create_db_engine()`.
2. **An optional constrained string crashed on `null`.** `Annotated[str | None, StringConstraints(max_length=500)]` applied the length check to `None`. The constraint now sits on `str` only: `Annotated[str, ...] | None`.
3. **RESTRICT would have broken account deletion.** The Android Room schema uses `RESTRICT`, but in PostgreSQL that's checked mid-statement, so deleting a user (cascading to categories and transactions together) would fail. The backend uses the default `NO ACTION`, which is checked at the end of the statement. A test proves user deletion works.
4. **Planned change from the roadmap:** the "in use → 409" rule (moved from Phase 1) is now implemented and tested.

## Interview Notes

- *"Why filter on the server?"* The client only downloads one page, the database uses indexes, and every client (Android, iOS, web) gets the same rules.
- *"Why limit/offset AND total?"* `total` tells the client whether more pages exist. (For very large tables, keyset/cursor pagination avoids slow big offsets.)
- *"Why add `id` to ORDER BY?"* Rows with equal sort values could change order between queries, so items would be duplicated or skipped across pages.
- *"RESTRICT vs NO ACTION?"* Both block deleting a referenced row. RESTRICT checks immediately; NO ACTION checks at the end of the statement (or transaction, if deferred), so cascades in the same statement can clean up first.
- *"422 vs 409 vs 404?"* 404 = the URL's resource isn't there (or isn't yours). 422 = the request body is invalid, including ids in it that don't exist. 409 = valid request, but it conflicts with current data (duplicate, in use).
- *"How do you store times?"* As TIMESTAMPTZ (an exact moment), communicate in UTC with an offset, and convert to local time only for display.

## Learning Checklist

- [ ] Read `TransactionRepository._conditions()` and write the SQL it produces for one filter combination (tip: set `SQL_ECHO=true` and watch the console)
- [ ] Explain why `[dateFrom, dateTo)` is half-open and how "This month" maps to it
- [ ] Explain why "50%" must be escaped in a LIKE search
- [ ] Explain why sending another user's `categoryId` in the BODY must be checked
- [ ] Explain the three foreign key delete rules in `transactions`
- [ ] In Swagger, log in as the demo user and filter transactions by this month and type

## Future Improvements

- Phase 4: budgets per category per month and live account balances (sums over transactions)
- Phase 5: dashboard and reports (`GROUP BY` month/category in the user's time zone)
- Later: keyset (cursor) pagination for very large histories, full-text search, transfers between accounts (two linked transactions in one database transaction)
