from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_dashboard():
    assert client.get("/").status_code == 200


def test_create_card_route_and_trip():
    route = client.post("/api/routes", json={"name":"المركز-النهضة","origin":"المركز","destination":"النهضة","fare":500})
    assert route.status_code == 201
    bus = client.post("/api/buses", json={"plate_number":"RQA-101","route_id":route.json()["id"]})
    assert bus.status_code == 201
    card = client.post("/api/cards", json={"nfc_uid":"TEST-NFC-001","holder_name":"راكب تجريبي"})
    assert card.status_code == 201
    assert client.post(f"/api/cards/{card.json()['id']}/topup", json={"amount":2000}).status_code == 201
    assert client.post("/api/trips", json={"card_uid":"TEST-NFC-001","bus_id":bus.json()["id"]}).status_code == 201
