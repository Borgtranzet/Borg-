"""Read-only audit of legacy BORJ wallet amounts before the v2 migration.

Usage:
  DATABASE_URL='sqlite:////data/borg.db' python scripts/audit_legacy_wallet.py

This script never writes or alters database objects. Legacy amounts are interpreted
as whole NEW Syrian pounds (SYP), so 1 stored unit = 1 SYP. No x100 conversion.
"""
import json
import os
from decimal import Decimal, InvalidOperation
from sqlalchemy import create_engine, inspect, text


def as_whole_syp(value):
    if value is None:
        raise ValueError("NULL amount")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("invalid numeric amount")
    if not amount.is_finite():
        raise ValueError("non-finite amount")
    if amount != amount.to_integral_value():
        raise ValueError("fractional SYP amount needs manual review")
    return int(amount)


def main():
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL is required; no database was opened.")
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            if engine.dialect.name == "sqlite":
                conn.exec_driver_sql("PRAGMA query_only = ON")
            inspector = inspect(conn)
            tables = set(inspector.get_table_names())
            if "cards" not in tables:
                raise SystemExit("Audit stopped: cards table is missing.")
            specs = {
                "cards": ("balance", "nonnegative"),
                "topups": ("amount", "positive"),
                "trips": ("fare", "positive"),
            }
            report = {
                "mode": "READ_ONLY",
                "currency": "SYP",
                "unit": "new Syrian pound",
                "conversion_factor": 1,
                "tables": {},
                "safe_to_plan_migration": True,
            }
            for table, (column, rule) in specs.items():
                if table not in tables:
                    report["tables"][table] = {"status": "MISSING", "rows": 0}
                    if table == "cards":
                        report["safe_to_plan_migration"] = False
                    continue
                rows = conn.execute(text(f"SELECT {column} FROM {table}")).fetchall()
                total = 0
                errors = []
                for index, row in enumerate(rows, start=1):
                    try:
                        amount = as_whole_syp(row[0])
                        if rule == "nonnegative" and amount < 0:
                            raise ValueError("negative balance")
                        if rule == "positive" and amount <= 0:
                            raise ValueError("amount must be positive")
                        total += amount
                    except ValueError as exc:
                        errors.append({"row_number": index, "reason": str(exc)})
                report["tables"][table] = {
                    "status": "OK" if not errors else "REVIEW_REQUIRED",
                    "rows": len(rows),
                    "sum_syp": total if not errors else None,
                    "issues": errors[:100],
                    "issue_count": len(errors),
                }
                if errors:
                    report["safe_to_plan_migration"] = False
            print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
