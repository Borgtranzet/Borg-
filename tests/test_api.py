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
