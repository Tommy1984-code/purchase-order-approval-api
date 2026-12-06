# Architecture

## Goals

The middleware exists to let a Flutter app consume NAV Purchase Order approvals
without exposing SOAP XML, without sharing one privileged NAV identity, and
without duplicating NAV's approval logic.

Design constraints:

- NAV 2015 remains the source of truth for users, orders, permissions and the
  approval workflow.
- Only the six codeunit functions in the existing `PurchaseApprovalAPI` WSDL are
  used.
- Every SOAP call runs under the end user's own Windows/NAV identity over NTLM.
- No local user database, no fake authentication, no shared administrator
  account for ordinary users.
- Credentials and server addresses come from configuration, never source code.
- No Docker is required.

## Components

```text
app/
  api/
    deps.py            Bearer auth dependency, application service wiring
    v1/                health, auth and approvals routes
  core/
    config.py          Pydantic settings and URL construction
    exceptions.py      Typed application errors with HTTP status mapping
    exception_handlers.py
    logging.py         Console/JSON logging with request IDs
  middleware/
    request_context.py X-Request-ID, access logging, timing
  schemas/
    auth.py            Login request/response
    purchase_order.py  Order, line, action models
    common.py          Envelope and health models
  services/
    nav_soap_client.py SOAP envelopes, NTLM, retries, error mapping
    session_store.py   In-memory encrypted sessions
    auth_service.py    Login verification and rate limiting
    approval_service.py Order aggregation, approval/rejection orchestration
  utils/
    soap_parser.py     Safe XML parsing and fault extraction
    json_parser.py     JSON and integer parsing
  main.py              Application factory
```

The application is created by `create_app(settings, nav_client)`. Tests inject a
fake NAV client; production uses `NavSoapClient`.

## Login flow

```mermaid
sequenceDiagram
    participant F as Flutter
    participant API as FastAPI
    participant NAV as NAV 2015
    participant S as Session store

    F->>API: POST /api/v1/auth/login {domain, username, password}
    API->>API: Validate input and rate limit (IP + identity)
    API->>NAV: GetPendingApprovalsCount (NTLM, user identity)
    alt credentials valid
        NAV-->>API: pending count
        API->>S: Store SHA-256(token) + Fernet(password)
        API-->>F: 200 {access_token, expires_in, identity}
    else NAV rejects credentials
        NAV-->>API: HTTP 401
        API-->>F: 401 INVALID_CREDENTIALS
    end
```

The login call is a real NAV authorization check, not a local password check.
A user who cannot call `GetPendingApprovalsCount` cannot use the service.

Session details:

- A random 256-bit token is returned to the client.
- Only `SHA-256(token)` is stored as the dictionary key.
- The Windows password is encrypted with Fernet and kept only in process memory.
- Idle timeout is 15 minutes; absolute lifetime is 8 hours.
- Activity slides the idle deadline but never the absolute deadline.
- Logout, expiry, NAV authentication failure, and service restart invalidate
  sessions.

## Pending order flow

```mermaid
sequenceDiagram
    participant F as Flutter
    participant API as FastAPI
    participant S as Session store
    participant NAV as NAV 2015

    F->>API: GET /api/v1/approvals (Bearer token)
    API->>S: Resolve token -> NavCredentials
    API->>NAV: GetPendingApprovalsCount
    NAV-->>API: N
    par bounded by NAV_MAX_CONCURRENCY
        API->>NAV: GetPendingApprovalsAPI(1..N)
    end
    NAV-->>API: order headers
    par per order
        API->>NAV: GetOrderLineCount(orderNo)
        NAV-->>API: L
        API->>NAV: GetOrderLineAPI(orderNo, 1..L)
        NAV-->>API: item lines
    end
    API-->>F: JSON envelope with orders and items
```

NAV exposes no get-by-number or bulk line function, so the service must scan the
caller's pending list by 1-based index and fetch lines one at a time. A global
semaphore bounds simultaneous SOAP calls to `NAV_MAX_CONCURRENCY` (default 2).
Order headers and item lines are fetched concurrently within that bound.

Mapping:

| NAV JSON key | API field |
| --- | --- |
| `order_no` | `order_no` |
| `vendor` | `vendor` |
| `posting_date` | `posting_date` (`YYYY-MM-DD`) |
| `total_amount` | `total_amount` |
| `line_count` | `line_count` |
| `item_no` | `items[].item_no` |
| `description` | `items[].description` |
| `quantity` | `items[].quantity` |
| `amount_including_vat` | `items[].amount_including_vat` |

The header `line_count` is informative. The authoritative line count for
loading is `GetOrderLineCount`.

## Approval and rejection flow

```mermaid
sequenceDiagram
    participant F as Flutter
    participant API as FastAPI
    participant NAV as NAV 2015

    F->>API: POST /approvals/{order_no}/approve
    API->>NAV: GetPendingApprovalsCount + headers
    NAV-->>API: pending list
    API->>API: Confirm order is pending for this caller
    API->>NAV: ApproveOrder(orderNo)
    NAV-->>API: {"success": true, "message": "..."}
    API-->>F: 200 with NAV response
```

The middleware never approves an order that is absent from the caller's pending
list, and it never sends item-line indexes to the action endpoints. NAV performs
its own authorization and workflow checks; the middleware does not replicate
them.

Result mapping:

| NAV result | HTTP response |
| --- | --- |
| `{"success": true, "message": "..."}` | `200` |
| `{"error": "...not authorized..."}` | `403 UNAUTHORIZED` |
| `{"error": "...not found..."}` | `404 ORDER_NOT_FOUND` |
| `{"error": "..."}` | `409 BUSINESS_ERROR` |
| `{"success": false, "message": "..."}` | `409 BUSINESS_ERROR` |
| Missing `success`/`error` | `502 INVALID_UPSTREAM_RESPONSE` |

## Failure matrix

| Situation | Behaviour | Client sees |
| --- | --- | --- |
| NAV timeout on a read | One retry, then fail | `504 UPSTREAM_TIMEOUT` |
| NAV connection/TLS failure on a read | One retry, then fail | `503 SERVICE_UNAVAILABLE` |
| NAV timeout on approve/reject | No retry | `504 UPSTREAM_TIMEOUT` |
| SOAP fault (HTTP 500) | Logged server-side, generic response | `502 UPSTREAM_ERROR` |
| Malformed XML/JSON or missing fields | Fail closed | `502 INVALID_UPSTREAM_RESPONSE` |
| One order header fails in a list | Cancel siblings, fail whole list | `502`/`503`/`504` |
| One item line fails in a list | Fail whole list | `502`/`503`/`504` |
| NAV HTTP 401 during a session | Revoke token | `401 REAUTH_REQUIRED` |
| NAV HTTP 403 | Fail | `403 ACCESS_DENIED` |
| Order missing from pending list | No NAV action call | `404 ORDER_NOT_FOUND` |
| Invalid order number characters | Reject before SOAP | `422 VALIDATION_ERROR` |
| Unknown/expired token | Reject | `401 SESSION_EXPIRED` |

Read retries only cover `Timeout` and `ConnectionError`-class failures. HTTP
status codes, SOAP faults and response parsing errors are not retried. Approve
and reject are never retried, because a timeout after NAV may have already
committed the action.

## Concurrency and back-pressure

- One `asyncio.Semaphore` per `NavSoapClient`, shared by all requests.
- Default limit: 2 concurrent SOAP calls.
- `requests` is blocking, so calls run in worker threads through
  `anyio.to_thread.run_sync`.
- A fresh `requests.Session` is created and closed per SOAP call to avoid
  cross-user connection reuse.
- Server-side timeouts: connect 5 s, read 30 s by default.
- Response bodies are capped at 2 MB to bound memory usage.

This keeps NAV load predictable, at the cost of latency for large pending lists.

## Why sessions are in memory

The service must retain each user's Windows password between requests to
preserve per-user NTLM authorization. Storing it in a database would add a
high-value secret at rest and an operational burden. Instead:

- Passwords live only in RAM, encrypted with Fernet.
- Tokens are stored only as hashes.
- The process runs as a single Uvicorn worker so all requests see the same
  session store.
- A restart is safe: users log in again.

Before adding a second worker, replace `SessionManager` with a shared store
(for example Redis) that encrypts values and enforces the same TTLs. The Nav
client, API and schemas do not need to change.

## Configuration and environment

`Settings` validates required values at startup:

- `NAV_BASE_URL`, `NAV_INSTANCE`, `NAV_COMPANY`
- `SESSION_ENCRYPTION_KEY` must be a valid Fernet key
- concurrency, timeouts and session lifetimes must be positive
- absolute lifetime must exceed idle timeout

The NAV URL is built as:

```text
{NAV_BASE_URL}/{NAV_INSTANCE}/WS/{NAV_COMPANY}/Codeunit/{NAV_SERVICE_NAME}
```

Path segments are URL-encoded, so companies such as `Example Company` work correctly.
`NAV_SOAP_URL` overrides the whole URL when the deployment needs it.

## Observability

- `X-Request-ID` is accepted from a safe inbound value or generated.
- Every request logs method, path, status and duration.
- NAV calls log operation, status, duration and identity (never password).
- JSON log format is available for aggregation.
- The request ID is included in logs, so a client-reported failure can be traced.
- SOAP fault text is logged server-side but never returned to clients.

No metrics endpoint is included. If metrics are required, add them at the
reverse proxy or introduce an OpenTelemetry exporter without changing the API
contract.

## Extension points

- **Shared sessions:** implement the same interface as `SessionManager` with
  Redis.
- **Caching:** not enabled by design; NAV must remain the source of truth.
- **Metrics/tracing:** add middleware or OpenTelemetry instrumentation.
- **Additional NAV services:** add a separate client module; do not widen the
  approval client with unrelated responsibilities.
