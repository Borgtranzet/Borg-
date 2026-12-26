import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.main import create_app, migrate_legacy_card_number


@pytest.fixture
def client():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_app = create_app(
        test_engine,
        admin_username="test-admin",
        admin_password="test-password-that-is-long-enough",
        financial_operations_enabled=True,
        funding_approver_username="test-approver",
        funding_approver_password="test-approver-password-is-long",
    )
    with TestClient(test_app) as test_client:
        test_client.auth = ("test-admin", "test-password-that-is-long-enough")
        yield test_client
    test_engine.dispose()


def test_admin_routes_require_auth(client):
    client.auth = None
    assert client.get("/").status_code == 401
    assert client.get("/api/dashboard").status_code == 401
    client.auth = ("incorrect", "incorrect-password-is-long")
    assert client.get("/api/cards").status_code == 401
    assert client.get("/health").status_code == 200


def test_health_and_dashboard(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    readiness = client.get("/ready")
    assert readiness.status_code == 200
    assert readiness.json()["database"] == "ok"
    dashboard = client.get("/")
    assert dashboard.status_code == 200
    assert "إدارة النقل" in dashboard.text


def test_routes_cards_topups_and_trip_charge(client):
    route_response = client.post("/api/routes", json={
        "name": "المركز - النهضة",
        "origin": "المركز",
        "destination": "النهضة",
        "fare": 500,
    })
    assert route_response.status_code == 201
    route = route_response.json()

    bus_response = client.post("/api/buses", json={
        "plate_number": "RQA-101",
        "route_id": route["id"],
    })
    assert bus_response.status_code == 201
    bus = bus_response.json()

    card_response = client.post("/api/cards", json={
        "nfc_uid": "TEST-NFC-001",
        "holder_name": "راكب تجريبي",
    })
    assert card_response.status_code == 201
    card = card_response.json()

    insufficient = client.post("/api/trips", json={
        "card_uid": card["nfc_uid"],
        "bus_id": bus["id"],
    })
    assert insufficient.status_code == 402

    topup = client.post(f"/api/cards/{card['id']}/topup", json={"amount": 1200})
    assert topup.status_code == 201
    trip = client.post("/api/trips", json={
        "card_uid": card["nfc_uid"],
        "bus_id": bus["id"],
    })
    assert trip.status_code == 201
    assert trip.json()["fare"] == 500

    cards = client.get("/api/cards").json()
    assert cards[0]["balance"] == 700
    stats = client.get("/api/dashboard").json()
    assert stats["routes"] == 1
    assert stats["buses"] == 1
    assert stats["cards"] == 1
    assert stats["trips"] == 1
    assert stats["topup_total"] == 1200
    assert stats["revenue"] == 500


def test_duplicate_card_and_bus_are_conflicts(client):
    route = client.post("/api/routes", json={
        "name": "مسار تجريبي",
        "origin": "المدينة",
        "destination": "المحطة",
        "fare": 300,
    }).json()
    bus_payload = {"plate_number": "RQA-202", "route_id": route["id"]}
    assert client.post("/api/buses", json=bus_payload).status_code == 201
    assert client.post("/api/buses", json=bus_payload).status_code == 409

    card_payload = {"nfc_uid": "TEST-NFC-002", "holder_name": "راكب"}
    assert client.post("/api/cards", json=card_payload).status_code == 201
    assert client.post("/api/cards", json=card_payload).status_code == 409


def test_invalid_values_and_missing_records(client):
    invalid_route = client.post("/api/routes", json={
        "name": "مسار",
        "origin": "المدينة",
        "destination": "المحطة",
        "fare": -1,
    })
    assert invalid_route.status_code == 422
    missing_bus_route = client.post("/api/buses", json={
        "plate_number": "RQA-303",
        "route_id": 999,
    })
    assert missing_bus_route.status_code == 404
    missing_card_topup = client.post("/api/cards/999/topup", json={"amount": 100})
    assert missing_card_topup.status_code == 404



def test_legacy_database_migration_preserves_cards():
    legacy_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql("""
            CREATE TABLE cards (
                id INTEGER PRIMARY KEY,
                nfc_uid VARCHAR NOT NULL UNIQUE,
                holder_name VARCHAR NOT NULL,
                balance FLOAT NOT NULL DEFAULT 0,
                active INTEGER DEFAULT 1
            )
        """)
        connection.exec_driver_sql("""
            INSERT INTO cards (id, nfc_uid, holder_name, balance, active)
            VALUES (1, 'OLD-UID-001', 'بطاقة قديمة', 750, 1)
        """)

    migrate_legacy_card_number(legacy_engine)
    migrate_legacy_card_number(legacy_engine)

    with legacy_engine.connect() as connection:
        columns = {
            row[1] for row in connection.exec_driver_sql("PRAGMA table_info(cards)")
        }
        saved = connection.exec_driver_sql(
            "SELECT nfc_uid, holder_name, balance FROM cards WHERE id = 1"
        ).one()
        index_names = {
            row[1] for row in connection.exec_driver_sql("PRAGMA index_list(cards)")
        }

    assert "card_number" in columns
    assert "ix_cards_card_number" in index_names
    assert saved == ("OLD-UID-001", "بطاقة قديمة", 750)
    legacy_engine.dispose()



def test_driver_shift_and_expense_workflow(client):
    route = client.post("/api/routes", json={
        "name": "خط الساحة", "origin": "الساحة", "destination": "المحطة", "fare": 500
    }).json()
    bus = client.post("/api/buses", json={
        "plate_number": "RQA-DR-01", "route_id": route["id"]
    }).json()
    driver_response = client.post("/api/drivers", json={
        "full_name": "سائق تجريبي", "username": "driver-test-01",
        "password": "Long-Test-Password-123", "device_id": "CARDLAN-TEST-001"
    })
    assert driver_response.status_code == 201
    driver = driver_response.json()
    assert "password" not in driver
    assert client.get("/api/drivers").json()[0]["username"] == "driver-test-01"

    shift_response = client.post("/api/driver-shifts", json={
        "driver_id": driver["id"], "bus_id": bus["id"],
        "route_id": route["id"], "location_consent": True
    })
    assert shift_response.status_code == 201
    shift = shift_response.json()
    assert shift["location_tracking_enabled"] is True

    duplicate_shift = client.post("/api/driver-shifts", json={
        "driver_id": driver["id"], "bus_id": bus["id"],
        "route_id": route["id"]
    })
    assert duplicate_shift.status_code == 409

    expense = client.post("/api/driver-expenses", json={
        "shift_id": shift["id"], "amount_minor": 12500,
        "currency": "SYP", "category": "وقود", "note": "إيصال تجريبي"
    })
    assert expense.status_code == 201
    assert expense.json()["status"] == "PENDING"

    finance = client.get(f"/api/driver-finance/{driver['id']}")
    assert finance.status_code == 200
    assert finance.json()["pending_expenses"][0]["amount_minor"] == 12500

    ended = client.post(f"/api/driver-shifts/{shift['id']}/end")
    assert ended.status_code == 200
    assert ended.json()["status"] == "CLOSED"
    assert client.post(f"/api/driver-shifts/{shift['id']}/end").status_code == 404



def test_financial_ledger_is_idempotent_and_bus_reported(client):
    route = client.post("/api/routes", json={
        "name": "خط الحسابات", "origin": "المركز", "destination": "الجامعة", "fare": 400
    }).json()
    bus = client.post("/api/buses", json={
        "plate_number": "RQA-FIN-01", "route_id": route["id"]
    }).json()
    driver = client.post("/api/drivers", json={
        "full_name": "سائق مالي", "username": "driver-fin-01",
        "password": "Finance-Test-Password-123", "device_id": "CARDLAN-FIN-001"
    }).json()
    shift = client.post("/api/driver-shifts", json={
        "driver_id": driver["id"], "bus_id": bus["id"], "route_id": route["id"]
    }).json()

    payload = {
        "event_id": "fare-event-000001", "shift_id": shift["id"],
        "entry_type": "FARE_INCOME", "amount_minor": 400,
        "currency": "SYP", "source": "ADMIN_TEST"
    }
    created = client.post("/api/financial-entries", json=payload)
    assert created.status_code == 201
    duplicate = client.post("/api/financial-entries", json=payload)
    assert duplicate.status_code == 409

    report = client.get(f"/api/bus-finance/{bus['id']}")
    assert report.status_code == 200
    assert report.json()["totals_by_currency"]["SYP"]["income_minor"] == 400
    driver_report = client.get(f"/api/driver-finance/{driver['id']}")
    assert driver_report.status_code == 200
    assert driver_report.json()["totals_by_currency"]["SYP"]["net_minor"] == 400

    assert client.post(f"/api/driver-shifts/{shift['id']}/end").status_code == 200
    blocked = client.post("/api/financial-entries", json={
        **payload, "event_id": "fare-event-000002"
    })
    assert blocked.status_code == 409



def test_driver_login_session_and_self_service_shift(client):
    route = client.post("/api/routes", json={
        "name": "خط الساحة", "origin": "الساحة", "destination": "المحطة", "fare": 300
    }).json()
    bus = client.post("/api/buses", json={
        "plate_number": "RQA-SELF-01", "route_id": route["id"]
    }).json()
    driver = client.post("/api/drivers", json={
        "full_name": "سائق دخول", "username": "driver-login-01",
        "password": "Secure-Driver-Password-123", "device_id": "CARDLAN-SELF-001"
    }).json()

    bad_login = client.post("/api/driver/login", json={
        "username": "driver-login-01", "password": "wrong-password",
        "device_id": "CARDLAN-SELF-001"
    })
    assert bad_login.status_code == 401

    login = client.post("/api/driver/login", json={
        "username": "driver-login-01", "password": "Secure-Driver-Password-123",
        "device_id": "CARDLAN-SELF-001"
    })
    assert login.status_code == 200
    wrong_device = client.post("/api/driver/login", json={
        "username": "driver-login-01", "password": "Secure-Driver-Password-123",
        "device_id": "CARDLAN-OTHER-999"
    })
    assert wrong_device.status_code == 401

    token = login.json()["access_token"]
    driver_client = TestClient(client.app)
    driver_client.headers.update({"Authorization": f"Bearer {token}"})

    assert driver_client.get("/api/driver/me").json()["id"] == driver["id"]
    assert driver_client.get("/api/drivers").status_code == 401

    assignment = client.put(f"/api/drivers/{driver['id']}/assignment", json={
        "bus_id": bus["id"]
    })
    assert assignment.status_code == 200

    opened = driver_client.post("/api/driver/shifts", json={
        "bus_id": bus["id"], "route_id": route["id"], "location_consent": True
    })
    assert opened.status_code == 201
    shift_id = opened.json()["id"]
    assert opened.json()["location_tracking_enabled"] is True

    duplicate = driver_client.post("/api/driver/shifts", json={
        "bus_id": bus["id"], "route_id": route["id"]
    })
    assert duplicate.status_code == 409

    assert driver_client.post(f"/api/driver/shifts/{shift_id}/end").status_code == 200
    assert driver_client.get("/api/driver/me").status_code == 200
    assert driver_client.post("/api/driver/logout").status_code == 200
    assert driver_client.get("/api/driver/me").status_code == 401
    driver_client.close()



def test_open_shift_uniqueness_per_driver_and_bus(client):
    route = client.post("/api/routes", json={
        "name": "خط الورديات", "origin": "المركز", "destination": "الجامعة", "fare": 300
    }).json()
    bus1 = client.post("/api/buses", json={
        "plate_number": "RQA-UNQ-01", "route_id": route["id"]
    }).json()
    bus2 = client.post("/api/buses", json={
        "plate_number": "RQA-UNQ-02", "route_id": route["id"]
    }).json()
    driver1 = client.post("/api/drivers", json={
        "full_name": "سائق أول", "username": "shift-driver-01",
        "password": "Secure-Shift-Password-01", "device_id": "CARDLAN-SHIFT-001"
    }).json()
    driver2 = client.post("/api/drivers", json={
        "full_name": "سائق ثان", "username": "shift-driver-02",
        "password": "Secure-Shift-Password-02", "device_id": "CARDLAN-SHIFT-002"
    }).json()

    first = client.post("/api/driver-shifts", json={
        "driver_id": driver1["id"], "bus_id": bus1["id"], "route_id": route["id"]
    })
    assert first.status_code == 201

    # One driver cannot open a second bus while their first shift is open.
    second_bus_same_driver = client.post("/api/driver-shifts", json={
        "driver_id": driver1["id"], "bus_id": bus2["id"], "route_id": route["id"]
    })
    assert second_bus_same_driver.status_code == 409

    # One bus cannot be assigned to a second driver while its shift is open.
    same_bus_second_driver = client.post("/api/driver-shifts", json={
        "driver_id": driver2["id"], "bus_id": bus1["id"], "route_id": route["id"]
    })
    assert same_bus_second_driver.status_code == 409


def test_center_employee_device_bound_login_and_scope(client):
    center_response = client.post("/api/centers", json={
        "name": "مركز الساحة", "code": "RAQQA-01"
    })
    assert center_response.status_code == 201
    center = center_response.json()

    employee_response = client.post(f"/api/centers/{center['id']}/employees", json={
        "center_id": center["id"], "full_name": "موظف شحن",
        "username": "center-user-01",
        "password": "Secure-Center-Password-123",
        "device_id": "BORJ-ANDROID-DEVICE-001"
    })
    assert employee_response.status_code == 201

    wrong_device = client.post("/api/center/login", json={
        "username": "center-user-01",
        "password": "Secure-Center-Password-123",
        "device_id": "UNAPPROVED-DEVICE-999"
    })
    assert wrong_device.status_code == 401

    login = client.post("/api/center/login", json={
        "username": "center-user-01",
        "password": "Secure-Center-Password-123",
        "device_id": "BORJ-ANDROID-DEVICE-001"
    })
    assert login.status_code == 200
    token = login.json()["access_token"]
    center_client = TestClient(client.app)
    center_client.headers.update({"Authorization": f"Bearer {token}"})

    me = center_client.get("/api/center/me")
    assert me.status_code == 200
    assert me.json()["center"]["id"] == center["id"]

    card = client.post("/api/cards", json={
        "nfc_uid": "CENTER-TEST-UID-01", "holder_name": "راكب اختبار"
    }).json()
    assigned = client.patch(f"/api/cards/{card['id']}/number", json={
        "card_number": "BRJ-000001"
    })
    assert assigned.status_code == 200
    lookup = center_client.get("/api/center/cards/BRJ-000001")
    assert lookup.status_code == 200
    assert lookup.json()["card_number"] == "BRJ-000001"

    # v2 lookup must not silently expose or copy the legacy Float balance.
    v2_lookup = center_client.get("/api/center/v2/cards/BRJ-000001")
    assert v2_lookup.status_code == 200
    assert v2_lookup.json()["wallet_version"] == 2
    assert v2_lookup.json()["wallet_status"] == "NOT_INITIALIZED"
    assert v2_lookup.json()["balance_syp"] is None
    assert v2_lookup.json()["currency"] == "SYP"
    wallet_status = center_client.get("/api/center/wallet")
    assert wallet_status.status_code == 200
    assert wallet_status.json()["center_id"] == center["id"]
    assert wallet_status.json()["wallet_status"] == "NOT_INITIALIZED"
    assert wallet_status.json()["balance_syp"] is None
    receipts = center_client.get("/api/center/receipts")
    assert receipts.status_code == 200
    assert receipts.json()["center_id"] == center["id"]
    assert receipts.json()["receipts"] == []
    assert center_client.get("/api/center/cards/BRJ-999999").status_code == 404
    assert center_client.get("/api/cards").status_code == 401
    assert client.get("/api/center/receipts").status_code == 401
    # Center wallet and receipts are intentionally read-only until float funding,
    # approval, ledger posting and reconciliation are implemented and audited.
    assert center_client.post("/api/center/wallet").status_code == 405
    assert center_client.post("/api/center/topup", json={
        "amount_syp": 500, "idempotency_key": "must-not-be-accepted"
    }).status_code == 404
    assert center_client.post("/api/center/logout").status_code == 200
    assert center_client.get("/api/center/me").status_code == 401
    center_client.close()


def test_wallet_v2_isolated_integer_syp_and_idempotent():
    from sqlalchemy.orm import sessionmaker
    from app.database import Base
    from app.models import Card, WalletAccount, WalletTransaction
    from app.wallet import (
        IdempotencyConflict, InsufficientFunds, open_wallet_account,
        post_wallet_transaction,
    )

    wallet_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=wallet_engine)
    Session = sessionmaker(bind=wallet_engine, autocommit=False, autoflush=False)
    db = Session()
    try:
        card = Card(nfc_uid="WALLET-V2-UID-01", holder_name="اختبار محفظة", balance=275.0)
        db.add(card)
        db.commit()
        db.refresh(card)

        account = open_wallet_account(db, card.id)
        assert account.balance_syp == 0
        # Legacy balance is intentionally unchanged and not silently imported.
        db.refresh(card)
        assert card.balance == 275.0

        credit = post_wallet_transaction(
            db, card_id=card.id, amount_syp=1000,
            idempotency_key="center-credit-event-0001",
            kind="CENTER_CREDIT", reference="CENTER-RECEIPT-1",
        )
        assert credit.balance_after_syp == 1000

        retry = post_wallet_transaction(
            db, card_id=card.id, amount_syp=1000,
            idempotency_key="center-credit-event-0001",
            kind="CENTER_CREDIT", reference="CENTER-RECEIPT-1",
        )
        assert retry.id == credit.id
        assert db.query(WalletTransaction).count() == 1

        with pytest.raises(IdempotencyConflict):
            post_wallet_transaction(
                db, card_id=card.id, amount_syp=2000,
                idempotency_key="center-credit-event-0001",
                kind="CENTER_CREDIT", reference="CENTER-RECEIPT-1",
            )

        debit = post_wallet_transaction(
            db, card_id=card.id, amount_syp=-300,
            idempotency_key="fare-event-0001", kind="FARE_DEBIT",
        )
        assert debit.balance_after_syp == 700

        with pytest.raises(InsufficientFunds):
            post_wallet_transaction(
                db, card_id=card.id, amount_syp=-701,
                idempotency_key="fare-event-insufficient",
                kind="FARE_DEBIT",
            )

        account = db.query(WalletAccount).filter_by(card_id=card.id).one()
        assert account.balance_syp == 700
        db.refresh(card)
        assert card.balance == 275.0
    finally:
        db.close()
        wallet_engine.dispose()


def test_demo_mode_blocks_legacy_topups_and_fare_deductions():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_app = create_app(
        test_engine,
        admin_username="test-admin",
        admin_password="test-password-that-is-long-enough",
        financial_operations_enabled=False,
    )
    with TestClient(test_app) as test_client:
        test_client.auth = ("test-admin", "test-password-that-is-long-enough")
        route = test_client.post("/api/routes", json={
            "name": "مسار تجريبي", "origin": "المركز", "destination": "المحطة", "fare": 300
        }).json()
        bus = test_client.post("/api/buses", json={
            "plate_number": "DEMO-001", "route_id": route["id"]
        }).json()
        card = test_client.post("/api/cards", json={
            "nfc_uid": "DEMO-CARD-001", "holder_name": "راكب تجريبي"
        }).json()
        assert test_client.post(
            f"/api/cards/{card['id']}/topup", json={"amount": 100}
        ).status_code == 403
        assert test_client.post("/api/trips", json={
            "card_uid": card["nfc_uid"], "bus_id": bus["id"]
        }).status_code == 403
        assert test_client.post("/api/driver-expenses", json={
            "shift_id": 999, "amount_minor": 100, "currency": "SYP",
            "category": "وقود تجريبي"
        }).status_code == 403
        assert test_client.post("/api/financial-entries", json={
            "event_id": "demo-financial-event-001", "shift_id": 999,
            "entry_type": "TEST", "amount_minor": 100, "currency": "SYP",
            "source": "DEMO"
        }).status_code == 403
        assert test_client.get("/api/cards").json()[0]["balance"] == 0
    test_engine.dispose()

def test_transport_manager_is_read_only_and_finance_isolated():
    manager_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_app = create_app(
        manager_engine,
        admin_username="test-admin",
        admin_password="test-password-that-is-long-enough",
        transport_manager_username="transport-viewer",
        transport_manager_password="transport-manager-password-123",
    )
    with TestClient(test_app) as admin_client:
        admin_client.auth = ("test-admin", "test-password-that-is-long-enough")
        route = admin_client.post("/api/routes", json={
            "name": "خط الاختبار", "origin": "الساحة", "destination": "المحطة", "fare": 300
        }).json()
        bus = admin_client.post("/api/buses", json={
            "plate_number": "MANAGER-01", "route_id": route["id"]
        }).json()
        driver = admin_client.post("/api/drivers", json={
            "full_name": "سائق تشغيل", "username": "manager-driver-01",
            "password": "Secure-Manager-Driver-123", "device_id": "CARDLAN-MANAGER-001"
        }).json()
        shift = admin_client.post("/api/driver-shifts", json={
            "driver_id": driver["id"], "bus_id": bus["id"],
            "route_id": route["id"], "location_consent": False
        })
        assert shift.status_code == 201

        manager_client = TestClient(test_app)
        manager_client.auth = ("transport-viewer", "transport-manager-password-123")
        response = manager_client.get("/api/manager/operations")
        assert response.status_code == 200
        payload = response.json()
        assert payload["routes"][0]["name"] == "خط الاختبار"
        assert payload["buses"][0]["plate_number"] == "MANAGER-01"
        assert payload["active_shifts"][0]["driver_name"] == "سائق تشغيل"
        serialized = str(payload).lower()
        for forbidden in ("balance", "topup", "revenue", "amount", "financial", "card"):
            assert forbidden not in serialized

        assert manager_client.get("/api/dashboard").status_code == 401
        assert manager_client.get("/api/cards").status_code == 401
        assert manager_client.get("/api/topups").status_code == 401
        assert manager_client.post("/api/routes", json={
            "name": "مسار ممنوع", "origin": "أ", "destination": "ب", "fare": 200
        }).status_code == 401
        manager_client.close()
    manager_engine.dispose()


def test_center_v2_topup_endpoint_is_guarded_when_financial_operations_disabled():
    from fastapi.testclient import TestClient
    from app.main import create_app

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_app = create_app(
        test_engine,
        admin_username="test-admin",
        admin_password="test-password-that-is-long-enough",
        financial_operations_enabled=False,
    )
    with TestClient(test_app) as admin_client:
        admin_client.auth = ("test-admin", "test-password-that-is-long-enough")
        center = admin_client.post("/api/centers", json={
            "name": "مركز اختبار API", "code": "CENTER-API-LOCK"
        }).json()
        employee = admin_client.post(
            f"/api/centers/{center['id']}/employees",
            json={
                "center_id": center["id"],
                "full_name": "موظف API",
                "username": "api-center-lock",
                "password": "Secure-Center-Password-123",
                "device_id": "device-api-123",
            },
        )
        assert employee.status_code == 201
        login = admin_client.post("/api/center/login", json={
            "username": "api-center-lock",
            "password": "Secure-Center-Password-123",
            "device_id": "device-api-123",
        })
        assert login.status_code == 200
        center_client = TestClient(test_app)
        center_client.headers.update({
            "Authorization": "Bearer " + login.json()["access_token"]
        })
        response = center_client.post(
            "/api/center/v2/topups",
            json={
                "card_number": "CARD-NOT-NEEDED-WHEN-GATED",
                "amount_syp": 300,
                "idempotency_key": "api-topup-disabled-01",
            },
        )
        assert response.status_code == 403
        center_client.close()
    test_engine.dispose()


def test_center_funding_requires_independent_approval_and_is_idempotent(client):
    center = client.post("/api/centers", json={
        "name": "مركز تمويل إداري", "code": "CENTER-ADMIN-FUND"
    }).json()
    payload = {
        "amount_syp": 5000,
        "idempotency_key": "admin-funding-event-001",
        "reason": "تمويل رصيد تشغيل مركز الشحن",
        "external_reference": "BANK-SETTLEMENT-001",
    }
    # Legacy direct funding path is deliberately disabled.
    assert client.post(
        f"/api/centers/{center['id']}/wallet/fund",
        json={"amount_syp": 5000, "idempotency_key": "old-direct-funding-001"},
    ).status_code == 410

    created = client.post(
        f"/api/centers/{center['id']}/wallet/funding-requests", json=payload
    )
    assert created.status_code == 201
    request_id = created.json()["request_id"]
    assert created.json()["status"] == "PENDING"

    # Request creator cannot approve their own funding.
    assert client.post(
        f"/api/admin/center-funding-requests/{request_id}/approve"
    ).status_code == 401
    client.auth = ("test-approver", "test-approver-password-is-long")
    assert client.post(
        f"/api/admin/center-funding-requests/{request_id}/approve"
    ).status_code == 200
    approved = client.post(
        f"/api/admin/center-funding-requests/{request_id}/approve"
    )
    assert approved.status_code == 200
    assert approved.json()["replayed"] is True

    # Financial overview is restricted to the funding-request administrator.
    client.auth = ("test-admin", "test-password-that-is-long-enough")
    account = client.get("/api/admin/center-wallets").json()["wallets"][0]
    assert account["center_id"] == center["id"]
    assert account["balance_syp"] == 5000
    statement = client.get(
        f"/api/admin/center-wallets/{center['id']}/statement"
    ).json()
    assert statement["admin_funding_total_syp"] == 5000
    assert statement["closing_balance_syp"] == 5000
    assert statement["reconciled"] is True



def test_center_funding_approval_is_blocked_when_finance_gate_is_closed():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_app = create_app(
        test_engine,
        admin_username="test-admin",
        admin_password="test-password-that-is-long-enough",
        financial_operations_enabled=False,
        funding_approver_username="test-approver",
        funding_approver_password="test-approver-password-is-long",
    )
    with TestClient(test_app) as admin_client:
        admin_client.auth = ("test-admin", "test-password-that-is-long-enough")
        center = admin_client.post("/api/centers", json={
            "name": "مركز بوابة التمويل", "code": "CENTER-FUND-GATE"
        }).json()
        created = admin_client.post(
            f"/api/centers/{center['id']}/wallet/funding-requests",
            json={"amount_syp": 1000, "idempotency_key": "funding-gate-test-01",
                  "reason": "اختبار قفل التمويل", "external_reference": "TEST-REF-001"},
        )
        assert created.status_code == 201
        admin_client.auth = ("test-approver", "test-approver-password-is-long")
        response = admin_client.post(
            f"/api/admin/center-funding-requests/{created.json()['request_id']}/approve"
        )
        assert response.status_code == 403
        admin_client.auth = ("test-admin", "test-password-that-is-long-enough")
        assert admin_client.get("/api/admin/center-wallets").json()["wallets"][0]["balance_syp"] is None
    test_engine.dispose()



def test_admin_center_wallet_statement_reconciles_funding_and_date_range(client):
    center = client.post("/api/centers", json={
        "name": "مركز كشف الحساب", "code": "CENTER-STATEMENT"
    }).json()
    created = client.post(
        f"/api/centers/{center['id']}/wallet/funding-requests",
        json={"amount_syp": 7500, "idempotency_key": "statement-funding-0001",
              "reason": "تمويل لاختبار كشف الحساب", "external_reference": "STATEMENT-REF-001"},
    )
    assert created.status_code == 201
    client.auth = ("test-approver", "test-approver-password-is-long")
    funded = client.post(
        f"/api/admin/center-funding-requests/{created.json()['request_id']}/approve"
    )
    assert funded.status_code == 200
    client.auth = ("test-admin", "test-password-that-is-long-enough")

    statement = client.get(
        f"/api/admin/center-wallets/{center['id']}/statement"
    )
    assert statement.status_code == 200
    data = statement.json()
    assert data["currency"] == "SYP"
    assert data["opening_balance_syp"] == 0
    assert data["admin_funding_total_syp"] == 7500
    assert data["passenger_topups_total_syp"] == 0
    assert data["closing_balance_syp"] == 7500
    assert data["current_wallet_balance_syp"] == 7500
    assert data["reconciled"] is True
    assert len(data["transactions"]) == 1
    assert data["transactions"][0]["receipt_number"] == funded.json()["receipt_number"]

    ranged = client.get(
        f"/api/admin/center-wallets/{center['id']}/statement",
        params={"start_date": "2000-01-01", "end_date": "2100-01-01"},
    )
    assert ranged.status_code == 200
    assert ranged.json()["closing_balance_syp"] == 7500
    assert ranged.json()["reconciled"] is True

    invalid_range = client.get(
        f"/api/admin/center-wallets/{center['id']}/statement",
        params={"start_date": "2026-12-31", "end_date": "2026-01-01"},
    )
    assert invalid_range.status_code == 422


def test_passenger_account_is_card_bound_and_reads_only_wallet_v2(client):
    card = client.post("/api/cards", json={
        "nfc_uid": "PASSENGER-NFC-001",
        "card_number": "BORJ-000001",
        "holder_name": "راكب تجريبي",
    })
    assert card.status_code == 201
    card_id = card.json()["id"]

    created = client.post("/api/passengers", json={
        "card_number": "BORJ-000001",
        "username": "passenger-one",
        "password": "Passenger-Secure-Password-123",
    })
    assert created.status_code == 201
    assert created.json()["card_number"] == "BORJ-000001"

    duplicate_card = client.post("/api/passengers", json={
        "card_number": "BORJ-000001",
        "username": "passenger-two",
        "password": "Passenger-Secure-Password-456",
    })
    assert duplicate_card.status_code == 409

    login = client.post("/api/passenger/login", json={
        "username": "passenger-one",
        "password": "Passenger-Secure-Password-123",
    })
    assert login.status_code == 200
    passenger_client = TestClient(client.app)
    passenger_client.headers.update({
        "Authorization": "Bearer " + login.json()["access_token"]
    })

    profile = passenger_client.get("/api/passenger/me")
    assert profile.status_code == 200
    data = profile.json()
    assert data["card"]["card_number"] == "BORJ-000001"
    assert data["wallet"]["version"] == 2
    assert data["wallet"]["status"] == "NOT_INITIALIZED"
    serialized = str(data).lower()
    assert "balance" in serialized
    assert "legacy" not in serialized
    assert "old_balance" not in serialized

    assert passenger_client.get("/api/passenger/transactions").status_code == 200
    assert passenger_client.get("/api/dashboard").status_code == 401
    assert passenger_client.get("/api/cards").status_code == 401
    assert passenger_client.post("/api/passengers", json={
        "card_number": "BORJ-000001",
        "username": "passenger-three",
        "password": "Passenger-Secure-Password-789",
    }).status_code == 401

    registry = client.get("/api/passengers")
    assert registry.status_code == 200
    assert registry.json()[0]["id"] == created.json()["id"]

    assert passenger_client.post("/api/passenger/logout").status_code == 200
    assert passenger_client.get("/api/passenger/me").status_code == 401
    passenger_client.close()


def test_admin_can_disable_driver_and_revoke_driver_sessions(client):
    route = client.post("/api/routes", json={
        "name": "خط إيقاف سائق", "origin": "المدينة", "destination": "الجامعة", "fare": 30
    }).json()
    bus = client.post("/api/buses", json={
        "plate_number": "DRIVER-DISABLE-01", "route_id": route["id"]
    }).json()
    driver = client.post("/api/drivers", json={
        "full_name": "سائق إيقاف", "username": "driver-disable-01",
        "password": "Driver-Disable-Secure-123", "device_id": "CARDLAN-DISABLE-001"
    }).json()
    login = client.post("/api/driver/login", json={
        "username": "driver-disable-01", "password": "Driver-Disable-Secure-123",
        "device_id": "CARDLAN-DISABLE-001"
    })
    assert login.status_code == 200
    driver_client = TestClient(client.app)
    driver_client.headers.update({"Authorization": "Bearer " + login.json()["access_token"]})
    assert driver_client.get("/api/driver/me").status_code == 200
    disabled = client.patch(f"/api/drivers/{driver['id']}/status?active=false")
    assert disabled.status_code == 200
    assert driver_client.get("/api/driver/me").status_code == 401
    assert client.get("/api/drivers").json()[0]["device_id"] == "CARDLAN-DISABLE-001"
    driver_client.close()


def test_passenger_cannot_read_legacy_card_balance_or_admin_finance(client):
    card = client.post("/api/cards", json={
        "nfc_uid": "PASSENGER-ISOLATION-UID",
        "card_number": "BORJ-ISOLATION-001",
        "holder_name": "راكب عزل",
    }).json()
    client.post("/api/passengers", json={
        "card_number": "BORJ-ISOLATION-001", "username": "passenger-isolation",
        "password": "Passenger-Isolation-123",
    })
    login = client.post("/api/passenger/login", json={
        "username": "passenger-isolation", "password": "Passenger-Isolation-123"
    }).json()
    passenger_client = TestClient(client.app)
    passenger_client.headers.update({"Authorization": "Bearer " + login["access_token"]})
    profile = passenger_client.get("/api/passenger/me")
    assert profile.status_code == 200
    assert "balance" not in profile.json()["card"]
    assert "balance_syp" in profile.json()["wallet"]
    assert passenger_client.get("/api/admin/center-wallets").status_code == 401
    assert passenger_client.get("/api/driver-finance/1").status_code == 401
    passenger_client.close()


def test_driver_must_use_admin_assigned_bus_and_route(client):
    route1 = client.post("/api/routes", json={
        "name": "خط مخصص", "origin": "المحطة", "destination": "الجامعة", "fare": 30
    }).json()
    route2 = client.post("/api/routes", json={
        "name": "خط آخر", "origin": "المحطة", "destination": "السوق", "fare": 30
    }).json()
    bus1 = client.post("/api/buses", json={
        "plate_number": "ASSIGNED-BUS-001", "route_id": route1["id"]
    }).json()
    bus2 = client.post("/api/buses", json={
        "plate_number": "ASSIGNED-BUS-002", "route_id": route2["id"]
    }).json()
    driver = client.post("/api/drivers", json={
        "full_name": "سائق مخصص", "username": "assigned-driver",
        "password": "Assigned-Driver-Secure-123", "device_id": "CARDLAN-ASSIGN-001"
    }).json()
    login = client.post("/api/driver/login", json={
        "username": "assigned-driver", "password": "Assigned-Driver-Secure-123",
        "device_id": "CARDLAN-ASSIGN-001"
    }).json()
    driver_client = TestClient(client.app)
    driver_client.headers.update({"Authorization": "Bearer " + login["access_token"]})

    assert driver_client.get("/api/driver/options").json()["assigned"] is False
    denied = driver_client.post("/api/driver/shifts", json={
        "bus_id": bus1["id"], "route_id": route1["id"]
    })
    assert denied.status_code == 403

    assigned = client.put(f"/api/drivers/{driver['id']}/assignment", json={
        "bus_id": bus1["id"]
    })
    assert assigned.status_code == 200
    options = driver_client.get("/api/driver/options").json()
    assert options["assigned"] is True
    assert [x["id"] for x in options["buses"]] == [bus1["id"]]
    assert [x["id"] for x in options["routes"]] == [route1["id"]]

    wrong_bus = driver_client.post("/api/driver/shifts", json={
        "bus_id": bus2["id"], "route_id": route2["id"]
    })
    assert wrong_bus.status_code == 403
    wrong_route = driver_client.post("/api/driver/shifts", json={
        "bus_id": bus1["id"], "route_id": route2["id"]
    })
    assert wrong_route.status_code == 409
    started = driver_client.post("/api/driver/shifts", json={
        "bus_id": bus1["id"], "route_id": route1["id"]
    })
    assert started.status_code == 201
    removal = client.delete(f"/api/drivers/{driver['id']}/assignment")
    assert removal.status_code == 409
    driver_client.close()


def test_admin_can_disable_passenger_and_revoke_sessions(client):
    card = client.post("/api/cards", json={
        "nfc_uid": "PASSENGER-DISABLE-UID",
        "card_number": "BORJ-DISABLE-001",
        "holder_name": "راكب تعطيل",
    }).json()
    passenger = client.post("/api/passengers", json={
        "card_number": "BORJ-DISABLE-001",
        "username": "passenger-disable",
        "password": "Passenger-Disable-Secure-123",
    }).json()
    login = client.post("/api/passenger/login", json={
        "username": "passenger-disable",
        "password": "Passenger-Disable-Secure-123",
    })
    assert login.status_code == 200
    passenger_client = TestClient(client.app)
    passenger_client.headers.update({
        "Authorization": "Bearer " + login.json()["access_token"]
    })
    assert passenger_client.get("/api/passenger/me").status_code == 200
    disabled = client.patch(
        f"/api/passengers/{passenger['id']}/status?active=false"
    )
    assert disabled.status_code == 200
    assert passenger_client.get("/api/passenger/me").status_code == 401
    passenger_client.close()


def test_admin_can_disable_center_employee_and_revoke_session(client):
    center = client.post("/api/centers", json={
        "name": "مركز اختبار الإيقاف", "code": "CENTER-DISABLE-01"
    }).json()
    employee = client.post(f"/api/centers/{center['id']}/employees", json={
        "center_id": center["id"], "full_name": "موظف اختبار",
        "username": "center-disable-user",
        "password": "Center-Disable-Secure-123",
        "device_id": "CENTER-DISABLE-DEVICE-01"
    })
    assert employee.status_code == 201
    login = client.post("/api/center/login", json={
        "username": "center-disable-user",
        "password": "Center-Disable-Secure-123",
        "device_id": "CENTER-DISABLE-DEVICE-01"
    })
    assert login.status_code == 200
    center_client = TestClient(client.app)
    center_client.headers.update({
        "Authorization": "Bearer " + login.json()["access_token"]
    })
    assert center_client.get("/api/center/me").status_code == 200
    disabled = client.patch(
        f"/api/center/employees/{employee.json()['id']}/status?active=false"
    )
    assert disabled.status_code == 200
    assert center_client.get("/api/center/me").status_code == 401
    listed = client.get("/api/center/employees")
    assert listed.status_code == 200
    assert next(x for x in listed.json() if x["id"] == employee.json()["id"])["active"] is False
    center_client.close()
