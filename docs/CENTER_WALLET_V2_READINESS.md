# BORJ Center Wallet v2 — readiness review

## Verified repository state

- Branch: `borj-secure-development`
- The v2 card lookup endpoint exists at `GET /api/center/v2/cards/{card_number}`.
- The isolated wallet posting primitives exist in `app/wallet.py`.
- Center wallet balance/transaction tables exist in `app/models.py`.
- The current center API does **not** expose a center-funding endpoint or a center-to-card top-up endpoint.
- The legacy center lookup still returns the legacy floating-point balance. It must remain clearly labelled as legacy and must not be used by a v2 payment client.
- The known Wallet v2 commit `ce3f961e05857e7ef92a844381619ee071b62d14` has a successful GitHub Actions test run (run 51133107023).

## Production blockers

1. **No live top-up API:** Center employee login and card lookup do not yet authorize a wallet credit.
2. **No funded float lifecycle:** A center must receive an auditable, externally reconciled funding entry before it can top up passenger wallets. An administrator's manual assertion is not bank settlement evidence.
3. **Atomic double-entry posting:** A top-up must debit the center float and credit the passenger wallet in one database transaction. Any failure must roll back both sides.
4. **Idempotency:** The same request key and same payload must return the original receipt; a reused key with a different payload must be rejected.
5. **Concurrency:** Balance updates must be conditional SQL updates and protected by database constraints/transactions, not read-then-write arithmetic in application memory.
6. **Legacy isolation:** v2 operations must never update `cards.balance` or `topups`. Existing legacy endpoints must not be called by v2 clients.
7. **Receipt and reconciliation:** Every operation needs a unique receipt, employee, center, card, amount, timestamp, and before/after balances. Daily totals must reconcile center debits to card credits.
8. **Device security:** The current `device_id` is a client-supplied string, not strong device attestation. Do not treat it as proof of a trusted physical device.
9. **Operational safety:** Do not activate production charging until the backend is deployed over HTTPS, secrets are provisioned outside Git, backups are restore-tested, and staging tests pass against a restored copy.

## Required acceptance tests before real charging

- Underfunded center: reject with no card credit and no ledger row.
- Successful top-up: center debit equals card credit exactly.
- Retry with same key: one receipt and one debit/credit pair only.
- Same key with changed amount/card: reject.
- Inactive center, employee, card, or wallet: reject.
- Two concurrent top-ups against the same center float: never overspend.
- Legacy card balance and legacy top-up rows remain byte-for-byte unchanged.
- Reconciliation: sum of center top-up debits equals sum of wallet credits for each batch.

## Migration rule

Legacy balances are confirmed to be whole **new Syrian pounds**, conversion factor 1. A balance of 300 remains 300 SYP. Do not import until the authorized legacy export is supplied, independently reconciled, and tested in an isolated staging database.
