import asyncio
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, settings
from app.database import get_db
from app.main import app


def _request(method: str, path: str, **kwargs) -> httpx.Response:
    async def _call() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", timeout=5.0
        ) as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(asyncio.wait_for(_call(), timeout=10.0))


def test_health_ok(test_db_session: Session):
    res = _request("GET", "/health")
    assert res.status_code == 200
    body = res.json()
    assert body == {
        "status": "healthy",
        "service": "product-service",
        "version": "0.1.2",
        "database": "connected",
    }


def test_health_unavailable_returns_503():
    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise RuntimeError("postgresql://secretuser:secretpass@db:5432/prod_db unreachable")

    def broken_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = broken_db
    try:
        res = _request("GET", "/health")
        assert res.status_code == 503
        assert res.json()["database"] == "unavailable"
        assert "secretpass" not in res.text
    finally:
        app.dependency_overrides.clear()


def test_production_requirements_fail_closed():
    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        Settings(APP_ENV="production", DATABASE_URL=None, INTERNAL_SERVICE_TOKEN="tok").validate_production_requirements()

    with pytest.raises(RuntimeError, match="SQLite is disallowed"):
        Settings(APP_ENV="production", DATABASE_URL="sqlite:///./a.db", INTERNAL_SERVICE_TOKEN="tok").validate_production_requirements()

    with pytest.raises(RuntimeError, match="INTERNAL_SERVICE_TOKEN is required"):
        Settings(
            APP_ENV="production",
            DATABASE_URL="postgresql://u:p@pg:5432/db",
            INTERNAL_SERVICE_TOKEN=None,
        ).validate_production_requirements()

    valid = Settings(
        APP_ENV="production",
        DATABASE_URL="postgresql://u:p@pg:5432/db",
        INTERNAL_SERVICE_TOKEN="prod_secret_token_123",
    )
    valid.validate_production_requirements()
    assert valid.resolved_database_url.startswith("postgresql+psycopg://")


def test_unauthorized_and_fail_closed_writes(test_db_session: Session, auth_headers: dict):
    create_payload = {
        "name": "Wireless Mouse",
        "sku": "WM-100",
        "price": "999.00",
        "stock_quantity": 5,
        "category": "Peripherals",
    }
    # Create one product legitimately first
    created = _request("POST", "/api/v1/products", json=create_payload, headers=auth_headers)
    assert created.status_code == 201
    pid = created.json()["id"]

    # Missing token -> 401
    assert _request("POST", "/api/v1/products", json=create_payload).status_code == 401
    assert _request("PATCH", f"/api/v1/products/{pid}", json={"name": "New"}).status_code == 401
    assert _request("DELETE", f"/api/v1/products/{pid}").status_code == 401
    assert _request("POST", f"/api/v1/products/{pid}/stock", json={"delta": 1, "reason": "RESTOCK"}).status_code == 401
    assert _request("GET", f"/api/v1/products/{pid}/stock-movements").status_code == 401

    # Invalid token -> 401
    bad_hdr = {"X-Internal-Service-Token": "wrong_token"}
    assert _request("POST", "/api/v1/products", json=create_payload, headers=bad_hdr).status_code == 401
    assert _request("PATCH", f"/api/v1/products/{pid}", json={"name": "New"}, headers=bad_hdr).status_code == 401

    # Fail closed if server token unset -> 500
    saved = settings.INTERNAL_SERVICE_TOKEN
    try:
        settings.INTERNAL_SERVICE_TOKEN = None
        res_500 = _request("POST", "/api/v1/products", json=create_payload, headers=auth_headers)
        assert res_500.status_code == 500
    finally:
        settings.INTERNAL_SERVICE_TOKEN = saved


def test_crud_and_public_read(test_db_session: Session, auth_headers: dict):
    res = _request(
        "POST",
        "/api/v1/products",
        json={
            "name": "Mechanical Keyboard",
            "description": "Tactile switches",
            "sku": " kb-mech-01 ",
            "price": "3499.5",
            "stock_quantity": 12,
            "category": "Peripherals",
        },
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text
    prod = res.json()
    assert prod["sku"] == "KB-MECH-01"
    assert prod["currency"] == "INR"
    assert Decimal(str(prod["price"])) == Decimal("3499.50")

    # Public read without auth headers
    get_res = _request("GET", f"/api/v1/products/{prod['id']}")
    assert get_res.status_code == 200
    assert get_res.json()["sku"] == "KB-MECH-01"

    # Update
    patch_res = _request(
        "PATCH",
        f"/api/v1/products/{prod['id']}",
        json={"price": "3299.00", "currency": "usd"},
        headers=auth_headers,
    )
    assert patch_res.status_code == 200
    assert Decimal(str(patch_res.json()["price"])) == Decimal("3299.00")
    assert patch_res.json()["currency"] == "USD"

    # Delete
    del_res = _request("DELETE", f"/api/v1/products/{prod['id']}", headers=auth_headers)
    assert del_res.status_code == 204
    assert _request("GET", f"/api/v1/products/{prod['id']}").status_code == 404


def test_list_pagination_and_filters(test_db_session: Session, auth_headers: dict):
    items = [
        {"name": "Item A", "sku": "SKU-A", "price": "100.00", "stock_quantity": 5, "category": "Books", "is_active": True},
        {"name": "Item B", "sku": "SKU-B", "price": "200.00", "stock_quantity": 5, "category": "Books", "is_active": True},
        {"name": "Item C", "sku": "SKU-C", "price": "300.00", "stock_quantity": 5, "category": "Audio", "is_active": True},
        {"name": "Item D", "sku": "SKU-D", "price": "400.00", "stock_quantity": 0, "category": "Books", "is_active": False},
    ]
    for item in items:
        assert _request("POST", "/api/v1/products", json=item, headers=auth_headers).status_code == 201

    p1 = _request("GET", "/api/v1/products?page=1&page_size=2").json()
    assert p1["total"] == 4
    assert p1["total_pages"] == 2
    assert len(p1["items"]) == 2

    p2 = _request("GET", "/api/v1/products?page=2&page_size=2").json()
    assert len(p2["items"]) == 2

    filtered = _request("GET", "/api/v1/products?category=Books&active_only=true").json()
    assert filtered["total"] == 2
    assert all(p["category"] == "Books" and p["is_active"] for p in filtered["items"])


def test_duplicate_sku_and_validation_errors(test_db_session: Session, auth_headers: dict):
    base = {
        "name": "USB-C Hub",
        "sku": "HUB-001",
        "price": "1250.00",
        "stock_quantity": 10,
        "category": "Accessories",
    }
    assert _request("POST", "/api/v1/products", json=base, headers=auth_headers).status_code == 201
    dup = _request("POST", "/api/v1/products", json={**base, "sku": "hub-001"}, headers=auth_headers)
    assert dup.status_code == 409

    bad_payloads = [
        {**base, "sku": "BAD1", "price": "0"},
        {**base, "sku": "BAD2", "price": "-10.00"},
        {**base, "sku": "BAD3", "price": "19.999"},
        {**base, "sku": "BAD4", "currency": "XYZ"},
        {**base, "sku": "BAD5", "stock_quantity": -1},
        {**base, "sku": "BAD6", "name": "A"},
        {**base, "sku": "BAD7", "unexpected_field": True},
    ]
    for payload in bad_payloads:
        assert _request("POST", "/api/v1/products", json=payload, headers=auth_headers).status_code == 422


def test_stock_adjustment_movement_history_and_db_constraints(
    test_db_session: Session, auth_headers: dict
):
    created = _request(
        "POST",
        "/api/v1/products",
        json={
            "name": "SSD 1TB",
            "sku": "SSD-1TB",
            "price": "5999.00",
            "stock_quantity": 5,
            "category": "Storage",
        },
        headers=auth_headers,
    ).json()
    pid = created["id"]

    # Valid adjustments
    r1 = _request("POST", f"/api/v1/products/{pid}/stock", json={"delta": 10, "reason": "RESTOCK"}, headers=auth_headers)
    assert r1.status_code == 200 and r1.json()["stock_quantity"] == 15

    r2 = _request("POST", f"/api/v1/products/{pid}/stock", json={"delta": -4, "reason": "ORDER_PLACED"}, headers=auth_headers)
    assert r2.status_code == 200 and r2.json()["stock_quantity"] == 11

    r3 = _request("POST", f"/api/v1/products/{pid}/stock", json={"delta": 1, "reason": "RETURN"}, headers=auth_headers)
    assert r3.status_code == 200 and r3.json()["stock_quantity"] == 12

    # Insufficient stock -> 409, stock unchanged, no movement recorded
    r_fail = _request("POST", f"/api/v1/products/{pid}/stock", json={"delta": -50, "reason": "ORDER_PLACED"}, headers=auth_headers)
    assert r_fail.status_code == 409
    assert _request("GET", f"/api/v1/products/{pid}").json()["stock_quantity"] == 12

    # Zero delta -> 422
    assert _request("POST", f"/api/v1/products/{pid}/stock", json={"delta": 0, "reason": "MANUAL_CORRECTION"}, headers=auth_headers).status_code == 422

    # Movement history audit trail
    hist = _request("GET", f"/api/v1/products/{pid}/stock-movements", headers=auth_headers)
    assert hist.status_code == 200
    hist_data = hist.json()
    assert hist_data["total"] == 3
    assert [m["quantity_delta"] for m in hist_data["items"]] == [1, -4, 10]
    assert [m["reason"] for m in hist_data["items"]] == ["RETURN", "ORDER_PLACED", "RESTOCK"]

    # Verify DB CHECK constraints directly
    with pytest.raises(IntegrityError):
        test_db_session.execute(
            text("UPDATE products SET stock_quantity = -1 WHERE id = :pid"),
            {"pid": pid},
        )
        test_db_session.commit()
    test_db_session.rollback()

    with pytest.raises(IntegrityError):
        test_db_session.execute(
            text("UPDATE products SET price = 0 WHERE id = :pid"),
            {"pid": pid},
        )
        test_db_session.commit()
    test_db_session.rollback()


def test_concurrent_stock_adjustments_sqlite(test_db_engine, auth_headers: dict):
    created = _request(
        "POST",
        "/api/v1/products",
        json={
            "name": "Concurrent Item",
            "sku": "CONC-01",
            "price": "500.00",
            "stock_quantity": 10,
            "category": "Testing",
        },
        headers=auth_headers,
    ).json()
    pid = created["id"]

    def deduct_three() -> int:
        return _request(
            "POST",
            f"/api/v1/products/{pid}/stock",
            json={"delta": -3, "reason": "ORDER_PLACED"},
            headers=auth_headers,
        ).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(lambda _: deduct_three(), range(6)))

    succeeded = statuses.count(200)
    rejected = statuses.count(409)
    assert succeeded == 3
    assert rejected == 3

    final_prod = _request("GET", f"/api/v1/products/{pid}").json()
    assert final_prod["stock_quantity"] == 1

    hist = _request("GET", f"/api/v1/products/{pid}/stock-movements", headers=auth_headers).json()
    assert hist["total"] == 3


def test_missing_product_404_and_no_secret_leak(test_db_session: Session, auth_headers: dict):
    res = _request("GET", "/api/v1/products/999999")
    assert res.status_code == 404
    assert "internal_product_token" not in res.text
    assert "sqlite" not in res.text.lower()


def test_metrics_endpoint_and_route_template_safety(test_db_session: Session):
    _request("GET", "/health")
    _request("GET", "/api/v1/products/876543")
    _request("GET", "/probe/secret-token-xyz")

    res = _request("GET", "/metrics")
    assert res.status_code == 200
    body = res.text
    assert "http_requests_total" in body
    assert "http_request_duration_seconds_bucket" in body
    assert 'path="/health"' in body
    assert 'path="/api/v1/products/{product_id}"' in body
    assert 'path="unmatched"' in body
    assert "876543" not in body
    assert "secret-token-xyz" not in body
