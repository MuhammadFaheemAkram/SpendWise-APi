"""
Business rules shared by several services.

Transactions (Phase 3) and recurring transactions (Phase 6) follow the same
rules for the ids in the request body, so the checks live here ONCE:

  1. the category must exist AND belong to the user           -> 422
  2. the account must exist AND belong to the user            -> 422
  3. the type must match the category's type                  -> 422
     (an EXPENSE can't be filed under "Salary")

Why 422 and not 404? The URL was fine; it's a value INSIDE the body that is
wrong. (See LEARNING_NOTES "Validating IDs From the Client".)

Android analogy: small reusable validators, used by more than one UseCase.
"""

import uuid

from sqlalchemy.orm import Session

from app.core.exceptions import BusinessRuleError
from app.models import Account, Category, TransactionType, User
from app.repositories import AccountRepository, CategoryRepository


def get_own_category(db: Session, user: User, category_id: uuid.UUID) -> Category:
    # get_by_id filters by user_id: another user's category is "not found".
    category = CategoryRepository(db).get_by_id(user.id, category_id)
    if category is None:
        raise BusinessRuleError(f"Category {category_id} was not found.")
    return category


def get_own_account(db: Session, user: User, account_id: uuid.UUID) -> Account:
    account = AccountRepository(db).get_by_id(user.id, account_id)
    if account is None:
        raise BusinessRuleError(f"Account {account_id} was not found.")
    return account


def ensure_type_matches_category(transaction_type: TransactionType, category: Category) -> None:
    # The two enums have the same values ("INCOME" / "EXPENSE"), so compare as text.
    if str(transaction_type) != str(category.type):
        raise BusinessRuleError(
            f"An {transaction_type} transaction can't use the {category.type} category '{category.name}'."
        )
