# BORJ Center Wallet v2 — readiness review

## Verified repository state (2026-12-23)

- All work is isolated on branch `borj-secure-development`; the default `main` branch has not been changed.
- Center employee login, center-scoped receipt history and read-only center float status exist.
- `POST /api/center/v2/topups` is implemented and requires an authenticated center employee.
- Request fields: `card_number`, positive integer `amount_syp`, and unique `idempotency_key`.
- The service `topup_passenger_wallet_from_center` posts a center debit and passenger Wallet v2 credit in one database transaction.
- Both journal entries use the same unique idempotency key and receipt reference. Same-payload retries return the existing receipt; conflicting reuse is rejected.
- The legacy `cards.balance` value and legacy `topups` table are not modified by the v2 service.
- The endpoint is guarded by `BORJ_ENABLE_FINANCIAL_OPERATIONS`; the application default and Render blueprint value are both `false`.
- The unit/integration tests cover atomic movement, retries, overdraft rejection, legacy balance isolation and disabled-mode access. See the latest GitHub Actions run before treating the latest changes as verified.

## Important deployment status

- A Render blueprint exists for a free demo web service in Frankfurt, but repository changes alone do not prove that the service has been created or deployed.
- The current blueprint does not provision a PostgreSQL database or persistent disk. Do not store real balances or passenger funds in its ephemeral SQLite configuration.
- No live deployment, production database, bank settlement integration, physical NFC transaction, or field acceptance test has been verified.
- `device_id` is currently a client-supplied identifier, not hardware attestation or cryptographic device authentication.

## Remaining production blockers

1. Provision managed PostgreSQL and configure a private `DATABASE_URL`; test migrations and backup/restore on staging.
2. Add a versioned database migration system. `create_all` is not a substitute for controlled schema migrations on an existing production database.
3. Build an admin-only center-funding approval workflow with settlement evidence, maker/checker approval, limits, and immutable audit records. Never fund float based only on a manual balance edit.
4. Add concurrent transaction tests against PostgreSQL, including simultaneous retries and simultaneous debits competing for the same float.
5. Strengthen center-device authentication, session revocation, rate limits, HTTPS-only deployment, secret rotation, and audit monitoring.
6. Reconcile center float debits against passenger wallet credits and provide daily exception reports.
7. Test NFC card technology and device compatibility on the actual CARDLAN terminals; do not assume UID-only reads prevent cloning.
8. Complete controlled pilot acceptance with test cards and no real money, then independent reconciliation and operational sign-off.

## Acceptance tests before real charging

- Underfunded center: reject without crediting the passenger or writing a partial journal.
- Successful top-up: center debit equals passenger credit exactly.
- Same idempotency key and same payload: one receipt and one debit/credit pair only.
- Same key with changed amount, card, or employee: reject.
- Inactive center, employee, card, or wallet: reject.
- Concurrent top-ups: never overspend center float or create duplicate credits.
- Legacy card balance and legacy top-up rows remain unchanged.
- Batch reconciliation: center top-up debits equal passenger wallet credits.

## Legacy balance rule

The legacy BORJ PAY balance is maintained separately. Do not migrate it automatically. Any migration must use an authorized export, preserve the confirmed 1:1 unit mapping for new Syrian pounds, and pass independent reconciliation in an isolated staging database.
