"""
Enumerations shared by models (database) and schemas (JSON).

`StrEnum` members ARE strings: CategoryType.EXPENSE == "EXPENSE" is True,
so they serialize to JSON as plain text, matching the Android app's values.

Android analogy: `enum class TransactionType { INCOME, EXPENSE }`.
"""

from enum import StrEnum


class CategoryType(StrEnum):
    """Whether a category groups money coming in or going out."""

    INCOME = "INCOME"
    EXPENSE = "EXPENSE"


class AccountType(StrEnum):
    """Where the money is kept."""

    CASH = "CASH"
    BANK = "BANK"
    WALLET = "WALLET"


class TransactionType(StrEnum):
    """Money in or money out. Must match the type of the transaction's category."""

    INCOME = "INCOME"
    EXPENSE = "EXPENSE"


class TransactionSort(StrEnum):
    """
    The ONLY sort orders the API accepts (same names as the Android app's
    TransactionSortOption). Never put a client-supplied column name straight
    into ORDER BY: a fixed list (a "whitelist") keeps clients from sorting by
    columns they shouldn't see, and from injecting SQL.
    """

    NEWEST = "NEWEST"
    OLDEST = "OLDEST"
    HIGHEST_AMOUNT = "HIGHEST_AMOUNT"
    LOWEST_AMOUNT = "LOWEST_AMOUNT"


class RecurrenceFrequency(StrEnum):
    """
    How often a recurring transaction repeats (Phase 6).
    The Android app has WEEKLY and MONTHLY; YEARLY is added for yearly bills
    (insurance, subscriptions) and teaches the 29 February edge case.
    """

    WEEKLY = "WEEKLY"
    MONTHLY = "MONTHLY"
    YEARLY = "YEARLY"
