"""
Account endpoints (all under /api/v1):

    GET    /accounts            list, each with its live balance
    POST   /accounts            create           -> 201
    GET    /accounts/{id}       one account
    PATCH  /accounts/{id}       partial update
    DELETE /accounts/{id}       delete           -> 204

Money fields are JSON strings: {"openingBalance": "3700.00", "balance": "7620.00"}.

AUTH (Phase 2): every endpoint here needs `Authorization: Bearer <token>`.
The service dependency requires the current user, so a missing or invalid
token answers 401 before any of this code runs, and only the logged-in
user's accounts are ever visible.

BALANCES (Phase 4): the service returns AccountBalance objects (account +
totals), and `AccountResponse.from_balance()` turns each into JSON.
"""

import uuid

from fastapi import APIRouter, status

from app.api.deps import AccountServiceDep
from app.schemas import AccountCreate, AccountResponse, AccountUpdate

router = APIRouter(prefix="/accounts", tags=["Accounts"])


@router.get("", response_model=list[AccountResponse])
def list_accounts(service: AccountServiceDep):
    """All your accounts, sorted by name, each with `income`, `expenses` and `balance`."""
    responses = []
    for item in service.list_accounts():
        responses.append(AccountResponse.from_balance(item))
    return responses


@router.post("", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
def create_account(account_in: AccountCreate, service: AccountServiceDep):
    """Create an account. **409** if the name is taken, **422** if the balance is negative."""
    return AccountResponse.from_balance(service.create_account(account_in))


@router.get("/{account_id}", response_model=AccountResponse)
def get_account(account_id: uuid.UUID, service: AccountServiceDep):
    return AccountResponse.from_balance(service.get_account(account_id))


@router.patch("/{account_id}", response_model=AccountResponse)
def update_account(account_id: uuid.UUID, account_in: AccountUpdate, service: AccountServiceDep):
    return AccountResponse.from_balance(service.update_account(account_id, account_in))


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(account_id: uuid.UUID, service: AccountServiceDep):
    service.delete_account(account_id)
