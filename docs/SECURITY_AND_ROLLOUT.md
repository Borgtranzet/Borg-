# BORJ Transit — Security and rollout plan

## Current status

This repository is an MVP. The current API has a single HTTP Basic administrator account. Top-up and trip endpoints are administrator-only. Trip requests have no client-generated transaction identifier, and the data model has no durable idempotency record or complete append-only financial ledger.

Do not connect live passenger balances or collect real fares using this MVP until the controls below are implemented, tested, and reviewed.

## Required security model

### Roles
- Administrator: manages routes, buses, cards, operators, and reports.
- Device: one credential per physical BORJ PAY terminal; can submit fare validations only for its assigned bus.
- Top-up center: one credential per center/operator; can credit cards within its permitted workflow.
- Driver: limited view of the assigned bus and payment outcomes; cannot change balances.

The administrator credential must never be embedded in an Android APK or shared with devices, drivers, or top-up centers.

### Device identity
Each terminal must have a server-side device record containing a device ID, assigned bus, status, and a revocable credential. Store only a password hash or keyed verifier server-side. Provision credentials individually over a secure administrative process. Never commit device secrets, production environment files, API tokens, or private keys to Git.

### Payment idempotency
Every payment attempt must carry a unique client-generated transaction ID that is reused on retries of that same attempt. The server must enforce a database uniqueness constraint on that ID and return the original result for a duplicate request. A retry must never debit a card twice. A new passenger tap must use a new transaction ID.

### Financial records
Record every credit, debit, reversal, and adjustment as a separate immutable ledger entry with a unique transaction ID, card ID (not passenger name), amount and currency/unit, transaction type, bus/device or top-up-center identity, server timestamp, outcome, and reason for rejected attempts.

Do not edit or delete posted financial entries. Correct mistakes with a separate reversal or adjustment entry and an audit reason. Balance updates and ledger writes must occur in one database transaction.

### Cards and privacy
Use the NFC UID or a separately issued card number as the card identifier. A passenger name must not be required for issuing or topping up a card. Mask full card identifiers in ordinary reports where practical.

### Deployment
- Use PostgreSQL for hosted production data; SQLite is for local development only.
- Require HTTPS; do not expose an unauthenticated database or admin interface.
- Use separate secrets for admin, each device, and each top-up center.
- Restrict admin access and enable strong unique passwords.
- Back up the database automatically and test restoration.
- Keep secrets out of GitHub and APK assets.
- Log security events without logging passwords, tokens, or full card secrets.

## Staged rollout
1. Development: implement roles, device enrollment, idempotency, ledger, and database migrations.
2. Automated tests: test duplicate requests, concurrent taps, insufficient balance, disabled cards/devices, failed database writes, and reversals.
3. Bench test: use test cards and one spare terminal with test balances only.
4. Pilot: enable a small controlled group of buses only after the terminal API protocol and APK configuration are confirmed.
5. Expansion: increase buses in stages after reconciling device totals, ledger totals, and cash/top-up records.
6. Cutover: keep the existing system available until the new system has passed acceptance and reconciliation.

## Acceptance criteria before real-money operation
- Repeating the same transaction ID produces one debit only.
- Two simultaneous taps cannot spend the same balance twice.
- A disabled card or device is rejected.
- A device cannot submit transactions for another bus.
- Every successful credit/debit has exactly one ledger entry.
- Daily totals reconcile with device-level transaction reports.
- A tested backup can be restored.
- The owner controls the GitHub repository, hosting account, domain, database, and secret rotation process.

## Known integration blockers
The repository alone does not reveal the currently installed BORJ PAY APK API URL, request format, authentication method, or offline queue behavior. These must be confirmed from app/device configuration or source code before claiming compatibility. Do not guess an endpoint or put credentials into an APK without a defined provisioning plan.