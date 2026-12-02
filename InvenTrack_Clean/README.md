# InvenTrack Advanced — Version 3.0

Version 3 adds account registration/login, signed bearer sessions, per-store data isolation, and optional hosted PostgreSQL/Neon storage while retaining the V2 inventory, billing, CSV, audit and ML features.

## V3 features
- Register a store account and sign in with email/password.
- Passwords are hashed using PBKDF2-HMAC-SHA256 (310,000 rounds); raw passwords are never stored.
- Signed HS256 bearer tokens expire after `TOKEN_TTL_HOURS` (default 24 hours).
- Tenant isolation: local mode creates one SQLite database per account; PostgreSQL mode creates one schema per account.
- Existing inventory, stock adjustments, invoices, cost snapshots, profit analytics, CSV import/export, audit history and Isolation Forest review remain available.
- Session token is held in browser `sessionStorage` and is cleared on authentication expiry.

## Run locally on Windows 10/11
1. Install Python 3.10+. Extract the ZIP and open `InvenTrack_Clean` in VS Code.
2. Create and activate a virtual environment:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend\requirements.txt
```

3. Set a stable signing secret in PowerShell (use a long random value):

```powershell
$env:INVENTRACK_SECRET_KEY = "replace-this-with-a-long-random-secret"
```

4. Start the API from the project root:

```powershell
python -m uvicorn backend.app.main:app --reload
```

5. Open `http://127.0.0.1:8000`, choose **Create account**, and create your store. API docs: `/docs`.

## Enable Neon / PostgreSQL
1. Create a PostgreSQL database in Neon. Copy its connection string (prefer the pooled connection string for serverless deployments).
2. Install dependencies as above, then set environment variables before starting the server:

```powershell
$env:DATABASE_URL = "postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require"
$env:INVENTRACK_SECRET_KEY = "your-long-random-secret"
python -m uvicorn backend.app.main:app --reload
```

The app creates a `public.users` account table and a separate `tenant_<account-id>` schema for each store. Tables are created within each tenant schema on first login. Keep the database URL and signing secret private; never commit `.env` files. For hosted deployments, use the platform's secret/environment-variable settings.

## Security and deployment notes
This is an educational V3 implementation, not a security-certified commercial product. Use HTTPS, a strong persistent secret, managed database backups, rate limiting, email verification, password reset, CSRF protections if switching to cookies, security monitoring, and a professional review before handling real customer data. Add role/permission management before inviting staff. Do not expose the development server with `--reload` publicly.

## API
- `POST /api/auth/register` — create account and isolated store
- `POST /api/auth/login` — sign in
- `GET /api/auth/me` — current account details (send bearer token)
- Existing `/api/products`, `/api/invoices`, `/api/summary`, `/api/analytics/profit`, `/api/ml/analyze`, `/api/audit`, `/api/policies` endpoints require authentication.
- `GET /api/health` remains public.

## Tests
Install dependencies, then run `python -m pytest -q` from the project root.

## Data locations
- Local auth database: `data/inventrack.sqlite3`
- Local store databases: `data/tenants/<account-id>.sqlite3`
- PostgreSQL mode: shared database, isolated `tenant_<account-id>` schemas.
