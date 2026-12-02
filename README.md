# Product Service Microservice

Independent FastAPI Product Catalog & Atomic Inventory Microservice for the KubeDeploy E-Commerce demonstration. Designed for containerized deployment to Kubernetes (`kind`) with strict database isolation, `Decimal` monetary precision, atomic inventory locking, and persistent stock movement audit history.

---

## 1. Architecture & Isolation

- **Autonomous Service:** Runs independently on `HOST:PORT` (default `0.0.0.0:8000`) with zero dependencies on the KubeDeploy control-plane database or `user-service`.
- **Database Isolation (`DATABASE_URL`):**
  - `APP_ENV=production` **requires** both a PostgreSQL `DATABASE_URL` (`postgresql+psycopg://...`) and a strong `INTERNAL_SERVICE_TOKEN`, failing immediately on startup if either is missing or if SQLite is configured.
  - `APP_ENV=development` / `test` allows isolated local SQLite (`sqlite:///./data/product_service.db`) or disposable pytest databases.
- **Atomic Inventory & Movement Audit:**
  - Stock adjustments use a single atomic conditional `UPDATE ... WHERE id = :id AND stock_quantity + :delta >= 0` paired with a `StockMovement` row insertion inside the **same database transaction**, ensuring no lost updates, no negative stock, and an immutable audit trail.

---

## 2. API Endpoints & Access Policies

| Method | Path | Access | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | Executes `SELECT 1`; returns `200 OK` or `503 Service Unavailable`. |
| `GET` | `/api/v1/products` | Public | Paginated listing (`page`, `page_size`, `category`, `active_only`). |
| `GET` | `/api/v1/products/{product_id}` | Public | Retrieves a single product (`200`, `404`). |
| `POST` | `/api/v1/products` | `X-Internal-Service-Token` | Creates a product (`201`, `401`, `409`, `422`). |
| `PATCH` | `/api/v1/products/{product_id}` | `X-Internal-Service-Token` | Partial update (`200`, `401`, `404`, `409`, `422`). |
| `DELETE` | `/api/v1/products/{product_id}` | `X-Internal-Service-Token` | Deletes product (`204`, `401`, `404`). |
| `POST` | `/api/v1/products/{product_id}/stock` | `X-Internal-Service-Token` | Atomic stock adjustment (`delta`, `reason`: `RESTOCK`, `ORDER_PLACED`, `RETURN`, `MANUAL_CORRECTION`). |
| `GET` | `/api/v1/products/{product_id}/stock-movements` | `X-Internal-Service-Token` | Retrieves persistent stock movement history (`200`, `401`, `404`). |

---

## 3. Product & Stock Movement Schema

- **`products`:** `id` (`Identity`), `name` (`2–120` chars), `description`, `sku` (`UNIQUE`, normalized uppercase), `price` (`Numeric(12, 2)`, `CHECK (price > 0)`), `currency` (`INR` default; `INR|USD|EUR|GBP`), `stock_quantity` (`Integer`, `CHECK (stock_quantity >= 0)`), `category`, `is_active`, `created_at`, `updated_at`.
- **`stock_movements`:** `id` (`Identity`), `product_id` (FK -> `products.id` `ON DELETE CASCADE`), `quantity_delta` (`CHECK (quantity_delta <> 0)`), `reason`, `created_at`.

---

## 4. Environment Configuration

Copy `.env.example` to `.env` for local runs (never commit `.env`):

```env
APP_ENV=development
HOST=0.0.0.0
PORT=8000
DATABASE_URL=sqlite:///./data/product_service.db
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
INTERNAL_SERVICE_TOKEN=<generate-a-strong-random-token>
```

---

## 5. Local Execution & Testing

```powershell
# 1. Create isolated virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Run bounded tests
pytest -v -p no:anyio

# 3. Start service
python -m app
```

---

## 6. Docker Build & Container Run

Multi-stage `python:3.12-slim` image running as non-root `appuser`:

```powershell
docker build -t product-service:latest .

docker run -d --name product-service -p 8000:8000 `
  -e APP_ENV=production `
  -e DATABASE_URL=postgresql+psycopg://product_svc:strongpass@postgres-host:5432/product_service_db `
  -e INTERNAL_SERVICE_TOKEN=replace_with_strong_token `
  product-service:latest
```
