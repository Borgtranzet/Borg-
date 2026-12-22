import csv

import pytest

from scripts.validate_wallet_import import validate


def write_export(path, rows, headers=None):
    headers = headers or ["card_id", "card_number", "active", "balance"]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


def test_valid_export_uses_new_syp_scale_one(tmp_path):
    source = tmp_path / "cards.csv"
    write_export(source, [
        {"card_id": "1", "card_number": "BRJ-000001", "active": "1", "balance": "300"},
        {"card_id": "2", "card_number": "BRJ-000002", "active": "0", "balance": "0"},
    ])
    report = validate(source)
    assert report["safe_to_import"] is True
    assert report["currency"] == "SYP"
    assert report["conversion_factor"] == 1
    assert report["rows"] == 2
    assert report["active_cards"] == 1
    assert report["inactive_cards"] == 1
    assert report["total_balance_syp"] == 300


@pytest.mark.parametrize("balance", ["-1", "1.5", "NaN", "Infinity", "not-a-number", ""])
def test_invalid_balances_block_import(tmp_path, balance):
    source = tmp_path / "cards.csv"
    write_export(source, [
        {"card_id": "1", "card_number": "BRJ-000001", "active": "1", "balance": balance},
    ])
    report = validate(source)
    assert report["safe_to_import"] is False
    assert report["issue_count"] == 1


def test_duplicate_card_ids_and_numbers_block_import(tmp_path):
    source = tmp_path / "cards.csv"
    write_export(source, [
        {"card_id": "1", "card_number": "BRJ-000001", "active": "1", "balance": "100"},
        {"card_id": "1", "card_number": "BRJ-000002", "active": "1", "balance": "200"},
        {"card_id": "3", "card_number": "BRJ-000001", "active": "1", "balance": "300"},
    ])
    report = validate(source)
    assert report["safe_to_import"] is False
    assert report["issue_count"] == 2


def test_missing_columns_block_import(tmp_path):
    source = tmp_path / "cards.csv"
    write_export(source, [{"card_id": "1"}], headers=["card_id"])
    report = validate(source)
    assert report["safe_to_import"] is False
    assert report["issue_count"] == 1


def test_empty_export_is_not_importable(tmp_path):
    source = tmp_path / "cards.csv"
    write_export(source, [])
    report = validate(source)
    assert report["rows"] == 0
    assert report["safe_to_import"] is False
