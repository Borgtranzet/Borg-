"""Read-only validator for a BORJ PAY legacy wallet CSV export.

Expected UTF-8 CSV headers:
  card_id,card_number,active,balance

This validates an export only. It never connects to or modifies a database and
never imports balances. Amounts are whole NEW Syrian pounds (SYP), scale=1.
"""
import argparse
import csv
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path


REQUIRED = {"card_id", "card_number", "active", "balance"}


def whole_syp(raw):
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        raise ValueError("invalid numeric balance")
    if not value.is_finite():
        raise ValueError("non-finite balance")
    if value != value.to_integral_value():
        raise ValueError("fractional SYP balance needs manual review")
    result = int(value)
    if result < 0:
        raise ValueError("negative balance")
    return result


def validate(path):
    report = {
        "mode": "READ_ONLY_CSV_VALIDATION",
        "currency": "SYP",
        "unit": "new Syrian pound",
        "conversion_factor": 1,
        "rows": 0,
        "active_cards": 0,
        "inactive_cards": 0,
        "total_balance_syp": 0,
        "issues": [],
        "issue_count": 0,
        "safe_to_import": False,
    }
    seen_ids, seen_numbers = set(), set()
    with Path(path).open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        headers = set(reader.fieldnames or [])
        missing = sorted(REQUIRED - headers)
        if missing:
            report["issues"].append({"row": 1, "reason": "missing columns: " + ", ".join(missing)})
            report["issue_count"] = len(report["issues"])
            return report
        for line, row in enumerate(reader, start=2):
            report["rows"] += 1
            try:
                card_id = int(str(row["card_id"]).strip())
                if card_id <= 0:
                    raise ValueError("card_id must be positive")
                if card_id in seen_ids:
                    raise ValueError("duplicate card_id")
                seen_ids.add(card_id)

                number = (row.get("card_number") or "").strip()
                if number:
                    if number in seen_numbers:
                        raise ValueError("duplicate card_number")
                    seen_numbers.add(number)

                active_raw = str(row["active"]).strip()
                if active_raw not in {"0", "1"}:
                    raise ValueError("active must be 0 or 1")
                balance = whole_syp(row["balance"])
                report["total_balance_syp"] += balance
                if active_raw == "1":
                    report["active_cards"] += 1
                else:
                    report["inactive_cards"] += 1
            except (ValueError, TypeError, KeyError) as exc:
                report["issues"].append({"row": line, "reason": str(exc)})
    report["issue_count"] = len(report["issues"])
    report["safe_to_import"] = report["rows"] > 0 and report["issue_count"] == 0
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file", help="Path to a BORJ PAY export CSV")
    args = parser.parse_args()
    try:
        report = validate(args.csv_file)
    except OSError as exc:
        raise SystemExit(f"Cannot read export: {exc}")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["safe_to_import"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
