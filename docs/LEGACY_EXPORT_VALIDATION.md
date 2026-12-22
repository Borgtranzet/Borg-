# BORJ PAY legacy export validation

The script `scripts/validate_wallet_import.py` validates a UTF-8 CSV export without
connecting to a database and without changing any source data.

## Required CSV columns

- `card_id`: stable positive integer from the legacy system
- `card_number`: printed card number; unique when present
- `active`: exactly `0` or `1`
- `balance`: whole new Syrian pounds (SYP)

The confirmed scale is **1 stored unit = 1 new SYP**. A balance of 300 stays 300;
there is no x100 conversion.

## Run

```bash
python scripts/validate_wallet_import.py /secure/read-only-export/cards.csv
```

Exit code 0 means the file passed these structural checks only. Exit code 2 means
the file must not be imported. The report includes row count, active/inactive
counts, total SYP, and row-level issues.

## Important limits

A successful CSV validation is not authorization to import or activate real
payments. Before any import:
1. Verify the export came from an authorized BORJ PAY administrator.
2. Compare row counts, active-card counts, and total SYP with a separately
   generated legacy report.
3. Include the legacy top-up and trip history in a separately reconciled export;
   this card-balance CSV alone is not a full historical migration.
4. Back up and restore-test a copy of the destination database.
5. Import to an isolated staging database, with one unique opening-balance
   transaction per card and a repeatable migration batch ID.
6. Reconcile every card and the aggregate total before production sign-off.

Never upload card cryptographic keys, passwords, bank credentials, or provider
secrets to GitHub. Never modify the legacy BORJ PAY database or devices as part
of this preparation.
