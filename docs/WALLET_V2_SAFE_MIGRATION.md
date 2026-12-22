# BORJ Wallet v2 — Safe migration gate

## Confirmed currency rule
The owner confirmed that all legacy BORJ PAY balances are already expressed in **new Syrian pounds (SYP)**. Therefore the legacy conversion factor is exactly **1**. A stored value of 300 remains 300 SYP. Never multiply or divide legacy values by 100.

## Non-negotiable isolation
- Work only on `borj-secure-development`.
- Do not alter BORJ PAY devices, its existing server, its database, or production credentials.
- Do not run schema changes or balance writes automatically at application startup.
- Keep legacy tables and transaction history intact; no destructive rename/drop/rewrite.
- No real-money top-up endpoint is enabled by this migration preparation.

## Current blocker
The legacy `cards.balance`, `topups.amount`, `trips.fare`, and `routes.fare` fields use floating-point storage. The existing legacy top-up endpoint updates `cards.balance` and inserts a `topups` row, but it has no client idempotency key or append-only wallet ledger. It is not suitable as the v2 financial posting path.

## Phase 1 — read-only audit
Run `python scripts/audit_legacy_wallet.py` against a **read-only copy** of the legacy database, using its DATABASE_URL. The script:
- opens SQLite in query-only mode;
- reads card balances, top-up amounts, and trip fares;
- treats each stored whole unit as one new SYP;
- reports fractional, negative, NULL, or non-finite values for manual review;
- does not change rows, schema, or balances.

Do not proceed if any table reports REVIEW_REQUIRED or if totals cannot be reconciled with the BORJ PAY export.

## Phase 2 — controlled v2 migration (not yet applied)
1. Take an encrypted database backup and verify a restore into an isolated test database.
2. Export card number, stable internal card ID, status, and exact legacy balance; do not export NFC secret keys.
3. Reconcile row counts and total SYP against an independently generated BORJ PAY report.
4. Create separate v2 wallet/account and immutable transaction-ledger tables. Use integer SYP units (scale = 1) consistently; never use binary float for money.
5. Import opening balances as one uniquely identified migration transaction per card. Preserve original card IDs and legacy rows.
6. Enforce database uniqueness for idempotency/event IDs and perform balance update plus ledger insert in one database transaction with row locking/atomic conditional update.
7. Run duplicate-request, concurrent-debit, insufficient-funds, rollback, restore, and old/new balance reconciliation tests.
8. Only after sign-off, enable v2 APIs for a small controlled pilot. Keep legacy endpoints isolated and disabled for new collections.

## Real-money activation prerequisites
A verified production host with TLS, managed secrets, monitored backups, access controls, approved payment-provider credentials, settlement/reconciliation procedure, and tested NFC card authentication are still required. UID-only NFC reads are not sufficient proof for a financial debit. Never put DESFire keys, passwords, bank credentials, or provider secrets in GitHub or an APK.

## Status
This commit adds only a read-only audit tool and this migration gate document. It does not change the database, transfer balances, enable top-ups, or connect payment devices.
