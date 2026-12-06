# API contract

Base path: `/api/v1` (configurable through `API_V1_PREFIX`).

All request and response bodies are JSON. The interactive contract is available
at `/docs` (Swagger UI) and `/redoc` (ReDoc) while `DOCS_ENABLED=true`.

## Conventions

- Authenticated endpoints require `Authorization: Bearer <token>`.
- Successful responses use `{ "success": true, "message": "...", "data": ... }`.
- Errors use `{ "success": false, "message": "...", "error_code": "...", "details": ... }`.
- Dates are ISO `YYYY-MM-DD`.
- Amounts and quantities are JSON numbers. Internally they are handled as
  `Decimal`; clients should format them for display, not for further financial
  arithmetic.
- Every response includes `X-Request-ID`. A safe inbound value is echoed;
  otherwise a new ID is generated. Include it in support reports.
- Pagination is not implemented. The pending list is the caller's complete NAV
  pending list.
- `order_no` is case-insensitive on input. Responses always contain NAV's
  canonical order number.

## Authentication

### `POST /auth/login`

Verifies the user's Windows/NAV credentials by calling
`GetPendingApprovalsCount` over NTLM. No local user is created.

Request:

```json
{
  "domain": "ABG",
  "username": "jdoe",
  "password": "user-supplied-password"
}
```

`domain` is optional. If `username` already contains `DOMAIN\user` or
`user@domain`, it is used as-is. Otherwise `domain` is prefixed when supplied.

Response `200`:

```json
{
  "success": true,
  "message": "Login successful",
  "data": {
    "access_token": "opaque-token",
    "token_type": "bearer",
    "expires_in": 900,
    "identity": "ABG\\jdoe"
  }
}
```

Notes:

- The token is an opaque 256-bit value. Only its SHA-256 hash is stored
  server-side.
- `expires_in` is the idle timeout in seconds. Activity extends the session up
  to the absolute lifetime (8 hours by default).
- A wrong password returns `401 INVALID_CREDENTIALS`. The response intentionally
  does not distinguish an unknown user from a wrong password.
- Five failed attempts per IP + identity within the window return
  `429 RATE_LIMITED` with a `Retry-After` header.

Errors: `401`, `403`, `422`, `429`, `502`, `503`, `504`.

### `POST /auth/logout`

Revokes the current token immediately.

Response `200`:

```json
{
  "success": true,
  "message": "Logged out",
  "data": { "logged_out": true }
}
```

Logging out is idempotent from the client's perspective. Reusing the token after
logout returns `401 SESSION_EXPIRED`.

## Health

### `GET /health`

Public liveness check. Does not contact NAV.

```json
{
  "success": true,
  "message": "Service is running",
  "data": { "status": "ok", "version": "1.0.0" }
}
```

### `GET /health/connection`

Authenticated connectivity check. Calls `GetPendingApprovalsCount` as the
current user.

```json
{
  "success": true,
  "message": "Connection OK",
  "data": {
    "connected": true,
    "pending_count": 2,
    "identity": "ABG\\jdoe"
  }
}
```

## Approvals

### `GET /approvals/count`

Returns the caller's pending approval count.

```json
{
  "success": true,
  "message": "Pending approval count retrieved",
  "data": { "count": 2 }
}
```

### `GET /approvals`

Returns every pending Purchase Order assigned to the caller, with all item
lines.

```json
{
  "success": true,
  "message": "Purchase Orders retrieved successfully",
  "data": {
    "total": 2,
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
      },
      {
        "order_no": "19PO-000350",
        "vendor": "Bantayehu Alamirew",
        "posting_date": "2026-12-03",
        "total_amount": 75.39,
        "line_count": 2,
        "items": [
          {
            "item_no": "200008",
            "description": "Preform 12.8gm Blue",
            "quantity": 10.0,
            "amount_including_vat": 35.1
          },
          {
            "item_no": "200009",
            "description": "Cap 28mm White",
            "quantity": 12.0,
            "amount_including_vat": 40.29
          }
        ]
      }
    ]
  }
}
```

When nothing is pending:

```json
{
  "success": true,
  "message": "No pending Purchase Orders",
  "data": { "total": 0, "orders": [] }
}
```

Failure behaviour: if any header or line cannot be loaded or parsed, the endpoint
returns an error (`502` or `504`) rather than a partial list. This is deliberate:
silently missing financial data is worse than a visible failure.

### `GET /approvals/{order_no}`

Returns one pending Purchase Order. `order_no` accepts letters, digits, `.`,
`_` and `-` (1–20 characters).

- `404 ORDER_NOT_FOUND` if the order is not in the caller's pending list. NAV
  has no get-by-number function, so the service scans the caller's pending list.
- Loading the order re-reads the header and item lines; NAV data is never
  cached.

Response shape: the same order object shown above.

### `POST /approvals/{order_no}/approve`

Approves the **entire** Purchase Order. Individual lines cannot be approved.

Response `200`:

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

The flow is:

1. Load the caller's pending list.
2. Confirm the order is in it (otherwise `404`).
3. Call NAV `ApproveOrder` under the caller's identity.
4. Translate NAV's JSON result.

NAV remains the final authority. `403 UNAUTHORIZED` means NAV refused the
operation; `409 BUSINESS_ERROR` means NAV rejected it for a business reason
(for example, the order is already closed).

**Timeout warning:** approve/reject are never retried automatically. If the
client receives `504 UPSTREAM_TIMEOUT`, the outcome is unknown. Refresh the pending
list before retrying, so an order that NAV already approved is not submitted
again.

### `POST /approvals/{order_no}/reject`

Rejects the entire Purchase Order. Same flow and response shape as approve, with
`"Purchase Order rejected"` as the message.

NAV business errors such as an authorization failure or a document that is no
longer open are mapped to `403` or `409` as described above.

## Data model

### PurchaseOrder

| Field | Type | Notes |
| --- | --- | --- |
| `order_no` | string | NAV Purchase Order number |
| `vendor` | string | Vendor display name |
| `posting_date` | string | ISO `YYYY-MM-DD` |
| `total_amount` | number | Amount including VAT |
| `line_count` | integer | Number of lines as reported by NAV |
| `items` | array | Item lines |

### OrderLine

| Field | Type | Notes |
| --- | --- | --- |
| `item_no` | string | NAV item number |
| `description` | string | Item description |
| `quantity` | number | Quantity |
| `amount_including_vat` | number | Line amount including VAT |

### Session semantics

- Idle timeout: 15 minutes by default (`SESSION_TTL_MINUTES`).
- Absolute lifetime: 8 hours by default (`SESSION_ABSOLUTE_HOURS`).
- Restarting the service invalidates all sessions.
- If NAV rejects the stored credentials mid-session, the token is revoked and
  the next call returns `401 REAUTH_REQUIRED`.

## Error codes

| HTTP | Code | Typical cause |
| --- | --- | --- |
| 401 | `AUTHENTICATION_REQUIRED` | No bearer token or wrong scheme |
| 401 | `INVALID_CREDENTIALS` | Login rejected by NAV |
| 401 | `SESSION_EXPIRED` | Idle/absolute expiry, logout, unknown or revoked token |
| 401 | `REAUTH_REQUIRED` | NAV rejected the session's credentials; log in again |
| 403 | `UNAUTHORIZED` | NAV authorization failure surfaced as a business error |
| 403 | `ACCESS_DENIED` | SOAP endpoint returned HTTP 403 |
| 404 | `ORDER_NOT_FOUND` | Order not pending for this user |
| 404 | `NOT_FOUND` | Unknown route |
| 405 | `METHOD_NOT_ALLOWED` | Unsupported method |
| 409 | `BUSINESS_ERROR` | NAV rejected the action |
| 422 | `VALIDATION_ERROR` | Invalid JSON or path parameter; `details` lists fields |
| 429 | `RATE_LIMITED` | Login failures exceeded; honor `Retry-After` |
| 502 | `UPSTREAM_ERROR` | SOAP fault, redirect, or unexpected NAV HTTP status |
| 502 | `INVALID_UPSTREAM_RESPONSE` | Malformed XML/JSON, missing fields, invalid data |
| 503 | `SERVICE_UNAVAILABLE` | Connection or TLS failure |
| 504 | `UPSTREAM_TIMEOUT` | Read/connect timeout |
| 500 | `INTERNAL_ERROR` | Unexpected error; check server logs with `X-Request-ID` |

## Validation example

```json
{
  "success": false,
  "message": "Request validation failed",
  "error_code": "VALIDATION_ERROR",
  "details": [
    { "field": "body.password", "message": "Field required" }
  ]
}
```
