# Purchase Approval API

Professional FastAPI middleware between the **Microsoft Dynamics NAV 2015
`PurchaseApprovalAPI` SOAP service** and the Flutter Purchase Order approval
app.

The service authenticates every user as their own Windows/NAV identity over
NTLM, keeps the user's NAV authorization intact for every SOAP call, and exposes
a small, stable JSON API for pending Purchase Orders and whole-order
approvals/rejections.

- **NAV stays the source of truth** for users, orders, authorization and the
  approval workflow.
- **No local user database**, no fake login, no shared service account for
  ordinary users.
- **Only the six existing NAV codeunit functions** are used. No new NAV methods
  and no approval logic are invented in the middleware.
- **Fail closed**: a pending list that cannot be fully loaded is never returned
  as silently incomplete financial data.

## Contents

- [Architecture](#architecture)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Running the service](#running-the-service)
- [API overview](#api-overview)
- [Response envelope](#response-envelope)
- [Error codes](#error-codes)
- [Failure and retry semantics](#failure-and-retry-semantics)
- [Security highlights](#security-highlights)
- [Tests and linting](#tests-and-linting)
- [Live read-only check](#live-read-only-check)
- [Project structure](#project-structure)
- [Limitations and scaling notes](#limitations-and-scaling-notes)
- [Further documentation](#further-documentation)

## Architecture

```text
Flutter app
    │  HTTPS + opaque bearer token
    ▼
FastAPI middleware  ── per-user NTLM ──▶  NAV 2015 PurchaseApprovalAPI
    │                                        (GetPendingApprovalsCount,
    │                                         GetPendingApprovalsAPI,
    │                                         GetOrderLineCount,
    │                                         GetOrderLineAPI,
    │                                         ApproveOrder,
    │                                         RejectOrder)
    └─ in-memory encrypted sessions (single worker)
```

Each HTTP request resolves the bearer token to that user's NAV credentials and
performs the SOAP call under the user's own identity. NAV therefore enforces
the same permissions it would enforce for that user in the NAV client.

Detailed flows, failure behaviour and scaling notes are in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Requirements

- Python **3.11+** (Ubuntu 24.04 ships Python 3.12)
- Network access from the API host to the NAV 2015 SOAP endpoint
- A valid Windows/NAV account for every end user
- No Docker required

## Quick start

### Ubuntu 24.04

```bash
sudo apt update
sudo apt install -y python3-venv python3-pip

git clone <repository-url> purchase-approval-backend
cd purchase-approval-backend

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

cp .env.example .env
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Put the generated value into SESSION_ENCRYPTION_KEY in .env
# Set NAV_BASE_URL, NAV_INSTANCE and NAV_COMPANY for your environment

python run.py
```

The API is then available at `http://localhost:8000`.

### Windows (development)

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python run.py
```

Open:

- Swagger UI: <http://localhost:8000/docs>
- ReDoc: <http://localhost:8000/redoc>
- Health: <http://localhost:8000/api/v1/health>

## Configuration

Configuration is read from environment variables and an optional `.env` file
in the working directory. Never commit `.env`; only `.env.example` belongs in
version control.

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `APP_NAME` | no | `Purchase Approval API` | OpenAPI title |
| `APP_SUMMARY` | no | `Purchase Order approval and rejection API` | OpenAPI one-line summary |
| `APP_DESCRIPTION` | no | short REST API description | OpenAPI description |
| `APP_VERSION` | no | `1.0.0` | Reported version |
| `ENVIRONMENT` | no | `development` | `development`, `staging` or `production` |
| `DEBUG` | no | `false` | Uvicorn auto-reload; keep `false` outside development |
| `APP_HOST` | no | `0.0.0.0` | Bind address used by `run.py` |
| `APP_PORT` | no | `8000` | Bind port used by `run.py` |
| `ROOT_PATH` | no | empty | Reverse-proxy path prefix, for example `/approvals-api` |
| `API_V1_PREFIX` | no | `/api/v1` | Versioned API prefix |
| `DOCS_ENABLED` | no | `true` | Exposes `/docs`, `/redoc`, `/openapi.json` |
| `LOG_LEVEL` | no | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `LOG_FORMAT` | no | `console` | `console` or `json` for log aggregation |
| `NAV_BASE_URL` | **yes** | — | NAV web server root, for example `http://navhost:7047` |
| `NAV_INSTANCE` | **yes** | — | NAV instance name, for example `ASKU` |
| `NAV_COMPANY` | **yes** | — | NAV company display name; spaces are URL-encoded automatically |
| `NAV_SERVICE_NAME` | no | `PurchaseApprovalAPI` | Codeunit web-service name |
| `NAV_SOAP_NAMESPACE` | no | `urn:microsoft-dynamics-schemas/codeunit/PurchaseApprovalAPI` | WSDL namespace and SOAPAction prefix |
| `NAV_SOAP_URL` | no | empty | Full endpoint override; when set it wins over the parts above |
| `NAV_CONNECT_TIMEOUT` | no | `5` | TCP connect timeout in seconds |
| `NAV_READ_TIMEOUT` | no | `30` | NAV response timeout in seconds |
| `NAV_MAX_CONCURRENCY` | no | `2` | Maximum concurrent SOAP requests |
| `NAV_RETRY_READ_ATTEMPTS` | no | `1` | Extra attempts for read-only calls on timeout/connection errors |
| `NAV_VERIFY_SSL` | no | `true` | TLS verification for HTTPS NAV endpoints |
| `NAV_CA_BUNDLE` | no | empty | Custom CA bundle path |
| `NAV_MAX_RESPONSE_BYTES` | no | `2000000` | Rejects unexpectedly large SOAP responses |
| `AUTH_DEFAULT_DOMAIN` | no | empty | Windows domain applied when the client sends only a username |
| `SESSION_ENCRYPTION_KEY` | **yes** | — | Fernet key used to encrypt Windows passwords in memory |
| `SESSION_TTL_MINUTES` | no | `15` | Idle session timeout |
| `SESSION_ABSOLUTE_HOURS` | no | `8` | Absolute session lifetime |
| `LOGIN_RATE_LIMIT_ATTEMPTS` | no | `5` | Failed logins allowed per window per IP+identity |
| `LOGIN_RATE_LIMIT_WINDOW_SECONDS` | no | `900` | Rate-limit window |
| `CORS_ORIGINS` | no | `[]` | JSON list, only needed for a browser client |
| `TRUSTED_HOSTS` | no | `["*"]` | JSON list; restrict in production |

Generate the session key once per environment:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

If the key is lost, restarting the service simply forces every user to log in
again. There is no persistent session data to migrate.

## Running the service

Development:

```bash
source .venv/bin/activate
python run.py
```

Production-style command:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --access-log
```

> **Keep one worker.** Sessions and rate-limit counters are held in process
> memory. Use one Uvicorn worker until a shared session store such as Redis is
> introduced. See [`docs/OPERATIONS.md`](docs/OPERATIONS.md) for a systemd unit
> and reverse-proxy example.

## API overview

All endpoints are versioned under `/api/v1`.

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| `GET` | `/health` | no | Liveness check |
| `GET` | `/health/connection` | bearer | Verify the caller's NAV connection and pending count |
| `POST` | `/auth/login` | no | Verify NAV credentials and issue a bearer token |
| `POST` | `/auth/logout` | bearer | Revoke the current token |
| `GET` | `/approvals/count` | bearer | Pending approval count for the caller |
| `GET` | `/approvals` | bearer | All pending Purchase Orders with item lines |
| `GET` | `/approvals/{order_no}` | bearer | One pending Purchase Order with item lines |
| `POST` | `/approvals/{order_no}/approve` | bearer | Approve the whole Purchase Order |
| `POST` | `/approvals/{order_no}/reject` | bearer | Reject the whole Purchase Order |

Login:

```bash
curl -s http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d "{\"domain\":\"ABG\",\"username\":\"jdoe\",\"password\":\"$NAV_PASSWORD\"}"
```

```json
{
  "success": true,
  "message": "Login successful",
  "data": {
    "access_token": "opaque-256-bit-token",
    "token_type": "bearer",
    "expires_in": 900,
    "identity": "ABG\\jdoe"
  }
}
```

List pending orders:

```bash
curl -s http://localhost:8000/api/v1/approvals \
  -H "Authorization: Bearer $TOKEN"
```

```json
{
  "success": true,
  "message": "Purchase Orders retrieved successfully",
  "data": {
    "total": 1,
    "orders": [
      {
        "order_no": "19PO-000351",
        "vendor": "Bantayehu Alamirew",
        "posting_date": "2026-12-04",
        "total_amount": 68.82,
        "line_count": 1,
        "items": [
          {
            "item_no": "200008",
            "description": "Preform 12.8gm Blue",
            "quantity": 22.0,
            "amount_including_vat": 68.82
          }
        ]
      }
    ]
  }
}
```

Approve or reject:

```bash
curl -s -X POST http://localhost:8000/api/v1/approvals/19PO-000351/approve \
  -H "Authorization: Bearer $TOKEN"
```

```json
{
  "success": true,
  "message": "Purchase Order approved",
  "data": {
    "order_no": "19PO-000351",
    "result": {
      "success": true,
      "message": "Purchase Order approved"
    }
  }
}
```

The middleware first checks that the order is in the caller's pending list, then
asks NAV to perform the action. NAV remains the final authority.

Full request/response definitions and status codes are in
[`docs/API.md`](docs/API.md) and the generated OpenAPI schema.

## Response envelope

Successful responses:

```json
{
  "success": true,
  "message": "Human-readable result",
  "data": {}
}
```

Error responses:

```json
{
  "success": false,
  "message": "Human-readable error",
  "error_code": "MACHINE_READABLE_CODE",
  "details": null
}
```

Dates are ISO `YYYY-MM-DD`; monetary values and quantities are JSON numbers.
Raw SOAP XML and NAV stack traces are never returned to the Flutter client.

## Error codes

| HTTP | `error_code` | Meaning |
| --- | --- | --- |
| 401 | `AUTHENTICATION_REQUIRED` | Missing or malformed bearer token |
| 401 | `INVALID_CREDENTIALS` | NAV rejected the username/password at login |
| 401 | `SESSION_EXPIRED` | Token expired, was revoked, or is unknown |
| 401 | `REAUTH_REQUIRED` | NAV rejected the stored credentials; log in again |
| 403 | `UNAUTHORIZED` | NAV refuses this operation for this user |
| 403 | `ACCESS_DENIED` | NAV returned HTTP 403 for the SOAP call |
| 404 | `ORDER_NOT_FOUND` | Order is not in the caller's pending list |
| 404 | `NOT_FOUND` | Unknown route |
| 405 | `METHOD_NOT_ALLOWED` | Unsupported HTTP method |
| 409 | `BUSINESS_ERROR` | NAV rejected the approval action (for example, already closed) |
| 422 | `VALIDATION_ERROR` | Invalid request body or order number |
| 429 | `RATE_LIMITED` | Too many failed logins; see `Retry-After` |
| 502 | `UPSTREAM_ERROR` | NAV SOAP fault, redirect, or unexpected HTTP error |
| 502 | `INVALID_UPSTREAM_RESPONSE` | NAV returned malformed or incomplete data |
| 503 | `SERVICE_UNAVAILABLE` | Connection/TLS failure or NAV unreachable |
| 504 | `UPSTREAM_TIMEOUT` | NAV did not respond within the configured timeout |
| 500 | `INTERNAL_ERROR` | Unexpected server error; details stay in server logs |

## Failure and retry semantics

- **Read operations** (`count`, pending header, line count, line) are retried
  once by default on connection errors and timeouts. The number of extra
  attempts is configurable with `NAV_RETRY_READ_ATTEMPTS`.
- **Approve and reject are never retried automatically.** A timeout after NAV
  may have committed the action is ambiguous, so the client must refresh the
  pending list and decide. This avoids double-processing.
- **Pending lists fail closed.** If any header or any item line cannot be
  loaded or parsed, the whole request returns `502`/`504` instead of partial
  financial data.
- **SOAP faults are translated** into a generic `UPSTREAM_ERROR`; the raw fault
  text is logged server-side but not exposed to clients.
- **NAV authorization is not bypassed.** Approve/reject first verifies the order
  is pending for the caller, then NAV performs its own authorization check.
- **Empty lists are valid.** A pending count of zero returns `total: 0` and an
  empty `orders` array.

## Security highlights

- Per-user NAV identity over **NTLM**; no shared administrator/service identity
  for normal users.
- Opaque 256-bit bearer tokens; only SHA-256 hashes are stored.
- Windows passwords are encrypted with **Fernet** and kept only in process
  memory, never in a database or on disk by the application.
- Idle timeout (15 minutes) and absolute lifetime (8 hours).
- Login rate limiting per client IP + identity.
- Passwords, tokens and authorization headers are never logged.
- Configuration comes from environment variables; no credentials in source.
- CORS is disabled by default and trusted hosts can be restricted.
- Documentation endpoints can be disabled with `DOCS_ENABLED=false`.

See [`docs/SECURITY.md`](docs/SECURITY.md) for the full security model and
operational checklist.

> If credentials were ever saved in Postman, a browser, or another tool, delete
> the saved request and rotate that Windows password. Do not reuse credentials
> from local tool storage in this service.

## Tests and linting

The automated suite runs against a fake NAV client and a fake HTTP session; it
never contacts NAV.

```bash
source .venv/bin/activate
pip install -r requirements-dev.txt

pytest
pytest --cov=app --cov-report=term-missing
ruff check .
```

Coverage includes login success/failure/rate limiting, token hashing and
expiry, empty and multi-order lists, multiple lines, SOAP faults, timeouts,
connection failures, malformed NAV payloads, approval/rejection, NAV business
errors, unauthorized access and fail-closed listing.

## Live read-only check

For controlled integration testing against the real NAV instance, use the
read-only script. It only calls `GetPendingApprovalsCount`,
`GetPendingApprovalsAPI`, `GetOrderLineCount` and `GetOrderLineAPI`. It never
approves or rejects.

```bash
source .venv/bin/activate
python -m scripts.nav_live_check --domain ABG --username jdoe
```

The password is requested with `getpass` and is not written to disk, logs or
shell history. Exit codes: `0` success, `1` NAV failure, `2` configuration
error, `130` cancelled.

## Project structure

```text
app/
  api/                 HTTP dependencies and versioned routes
  core/                Settings, exceptions, logging, error handlers
  middleware/          Request ID and access logging
  schemas/             Pydantic request/response models
  services/            NAV SOAP client, sessions, auth, approvals
  utils/               SOAP and JSON parsing
  main.py              Application factory
run.py                 Uvicorn entry point
scripts/
  nav_live_check.py    Read-only live smoke test
tests/                 Unit and API tests with fake NAV
docs/                  Architecture, API, security and operations guides
```

## Limitations and scaling notes

- Sessions are in memory. A restart logs everyone out; multiple workers would
  not share sessions. Run a single worker, or add a shared session store (for
  example Redis) before scaling out.
- Pending lists require one header call per order and one call per item line,
  because that is the shape of the NAV 2015 API. `NAV_MAX_CONCURRENCY` bounds
  the load on NAV.
- Approval is whole-order only. Item-line approvals are intentionally not
  supported.
- The middleware does not cache NAV data. Every request reflects the current
  NAV state.
- Token refresh is not implemented; clients should log in again after
  `expires_in` or a `401 SESSION_EXPIRED`.
- The NAV 2015 endpoint must remain reachable from the API host; SOAP XML never
  reaches the Flutter app.

## Further documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — components, sequences and
  failure matrix
- [`docs/API.md`](docs/API.md) — endpoint contract, examples and status codes
- [`docs/SECURITY.md`](docs/SECURITY.md) — security model and checklist
- [`docs/OPERATIONS.md`](docs/OPERATIONS.md) — deployment, monitoring and
  troubleshooting
