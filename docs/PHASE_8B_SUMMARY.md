# Phase 8B: The Rest of the App on the API

## Phase Goal

Finish moving the SpendWise Android app onto this API: budgets, recurring transactions, the dashboard, reports, account balances and settings. Remove the app's own money maths, so **one** implementation (the server's SQL) decides every number, while screens still show the last data offline.

This phase needed **no API changes**: every endpoint already existed from Phases 4–7. All the work is in the Android app (`~/AndroidStudioProjects/SpendWise`; details in its `docs/BACKEND_INTEGRATION.md`).

## What Was Implemented (in the app)

**Budgets**
- `GET /budgets?month=` per month, cached in Room (`replaceForMonth`).
- Create, edit and delete go to the server.
- `spent` is the server's live value; the stored `spentAmount` that never changed is gone.

**Recurring rules**
- Create, edit and delete go to the server.
- The **server's** scheduler creates the transactions. The WorkManager "reminder" and its dependency were removed (its `doWork()` did nothing).
- Edits no longer send dates, so the schedule never moves by accident.
- New **Yearly** frequency.

**Dashboard and monthly report**
- Come from `GET /dashboard` and `GET /reports/monthly`.
- The last answer per month is kept as JSON in a new `api_snapshots` table, so both screens work offline.

**Accounts**
- `income`, `expenses` and `balance` come from the server, cached with the accounts.

**Settings**
- Currency, budget start day and notifications sync with `/settings`; DataStore keeps a copy.
- The phone's time zone is sent when it differs from the server's (travel).
- Dark mode stays on the phone.
- Saving a setting offline now shows a snackbar instead of replacing the whole screen with an error.

**Data version**
- Every successful write bumps a counter. The dashboard, reports, budgets and accounts re-ask the server when it (or the month) changes.

**Removed**
- `FinanceAggregation.kt`, `CalculateAccountBalanceUseCase`, the reminder scheduler/worker, and 3 tests of the removed local maths.

**App tests**
- 41 unit tests, including 7 new **contract tests** that decode real API responses recorded in `src/test/resources/api/`.

## Backend Concepts Demonstrated

- One source of truth for calculations: the server; clients display
- Client-side caching of server-calculated responses (cache the answer, not the inputs)
- Cache invalidation after writes (a version counter; alternatives: push, WebSockets, ETags)
- PATCH semantics: send only what the user meant to change
- Per-user settings that change server behaviour, synced from a device (time zone)
- Contract tests between an API and its client

## Data Flow

```text
User adds a 3.25 expense on the phone
  POST /transactions -> 201 -> Room cache -> DataChangesRepository.version++
  DashboardViewModel  combine(month, version) -> GET /dashboard?month=2026-11 -> api_snapshots -> screen
  BudgetsViewModel    combine(month, version) -> GET /budgets?month=2026-11 -> Room
  AccountsViewModel   version                 -> GET /accounts              -> Room
  (all three were alive in the back stack; verified on the emulator)

Server down, app restarted
  DashboardViewModel -> GET /dashboard fails (NetworkException)
  api_snapshots["dashboard:2026-11"] -> the last numbers are shown
```

## Important Files (Android app)

- `data/repository/DashboardRepositoryImpl.kt`, `ReportRepositoryImpl.kt`: server answer → `api_snapshots`
- `core/database/entity/ApiSnapshotEntity.kt`, `dao/ApiSnapshotDao.kt`
- `data/repository/BudgetRepositoryImpl.kt`, `RecurringTransactionRepositoryImpl.kt`
- `data/settings/DataStoreSettingsRepository.kt`: server settings + time-zone sync
- `domain/repository/DataChangesRepository.kt`, `data/sync/DataChangesRepositoryImpl.kt`
- `data/mapper/ReportMappers.kt`, `BudgetMappers.kt`, `TransactionMappers.kt` (recurring dates)
- `src/test/resources/api/*.json` + `data/mapper/ApiContractTest.kt`

## Problems Found And Fixed During This Phase

1. **Stale screens after a write.** Before, the dashboard recalculated from Room whenever a transaction changed. With server numbers it would have shown old totals after "Add transaction". Fixed with the data version (verified: one POST, three refreshes).
2. **Settings errors replaced the whole screen.** Harmless when saving was local; with network saves it would blank the screen offline. Now a snackbar.
3. **The recurring edit bug from the original app.** Every edit or toggle recomputed `nextRunDate` ("now + 1 period"), silently moving the rent. PATCH bodies no longer contain dates.
4. **A zsh trap while recording the fixtures.** A loop variable named `path` overwrote `$PATH`, and `curl` "disappeared". Renamed; added to the learning notes.

## Verified on the Emulator

- Dashboard "Budget left" **$1,295.80** (server rule), Budgets with the server's spent, Accounts with the server's balances (total 9,155.80), Recurring with the server's rules and a Yearly option
- Add expense 3.25 → expenses 1,327.45, budget left 1,292.55, all from fresh server answers
- Budget start day 2 → November income 1,000.00 (the Nov 1 salary moves to October's cycle); set back to 1
- API stopped + cold restart → the dashboard still shows the last numbers
- Test data removed afterwards (5 demo transactions, start day 1, USD). The demo user's time zone is now `Asia/Karachi`, set by the app's sync to match the emulator.

## Interview Notes

- *"Where should totals be calculated, client or server?"* On the server: one implementation, every client agrees, and the client downloads results instead of raw rows. The client caches the results for offline use.
- *"How do you keep cached server data fresh on mobile?"* Refresh on screen entry, after writes (invalidate), on pull-to-refresh; for multi-device changes add push or ETags.
- *"How do you stop API changes from breaking the app?"* Contract tests on recorded responses, versioned APIs, tolerant parsing (`ignoreUnknownKeys`), and additive changes only.

## Learning Checklist

- [ ] Explain why the dashboard response is cached as JSON instead of in tables
- [ ] Trace what happens after "Add transaction" until the Budgets screen shows the new spent
- [ ] Rename `netBalance` in the app's `app/src/test/resources/api/dashboard.json` and watch `ApiContractTest` fail
- [ ] Explain why the recurring PATCH body has no `startDate`
- [ ] Turn the emulator to airplane mode and explain what still works, and why writes don't

## Future Improvements

- "Offline: last updated 10:16" hint on cached screens
- Push notifications (notificationsEnabled is already on the server) for due recurring payments
- Server-side search and paging in the Transactions screen for very long histories
- The next project: **async** FastAPI (Evently), as planned in Phase 1
