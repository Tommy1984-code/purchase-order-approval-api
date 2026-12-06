# Security model

## Scope

The service handles two sensitive values:

1. End-user Windows/NAV passwords, used transiently to perform NTLM calls.
2. Opaque bearer tokens issued to clients.

It also handles financial approval data and must prevent users from seeing or
acting on orders that NAV has not assigned to them.

The network path Flutter → API carries passwords and bearer tokens. It must be
HTTPS in every non-development environment.

## Authentication

- Login requires a Windows/NAV identity (`DOMAIN\user`, `user@domain`, or a bare
  username plus a separate domain).
- Credentials are verified by calling NAV `GetPendingApprovalsCount` over NTLM.
  There is no local password store and no local user table.
- A failed login returns the same `401 INVALID_CREDENTIALS` message whether the
  user is unknown or the password is wrong.
- Five failed attempts per client IP + identity within 15 minutes trigger
  `429 RATE_LIMITED`. The counter resets after a successful login.
- A user who is not authorized by NAV to call the codeunit is rejected at login
  with `403 UNAUTHORIZED`.

The service does not implement MFA. It inherits whatever authentication policy
the Windows/NAV environment enforces, using the password supplied by the user.

## Session and token handling

| Property | Implementation |
| --- | --- |
| Token format | Opaque random value from `secrets.token_urlsafe(32)` (256 bits) |
| Server-side storage | SHA-256 hash only, used as the dictionary key |
| Password storage | Fernet ciphertext, in process memory only |
| Idle timeout | 15 minutes by default, sliding on activity |
| Absolute lifetime | 8 hours by default, never extended |
| Logout | Immediate removal of the session record |
| NAV auth failure | Token revoked automatically |
| Restart | All sessions disappear; users log in again |

The Fernet key comes from `SESSION_ENCRYPTION_KEY`. It must be unique per
environment and stored in a secret manager or protected environment file, never
in source control. Rotating the key invalidates all sessions at the next
restart, which is an acceptable failure mode.

Tokens are bearer credentials. Clients must store them in the platform's secure
storage (for example Flutter secure storage), not in plain preferences or logs.

## Credential handling

- No password, token, or `Authorization` header is written to logs.
- The NAV client logs the identity, operation, status and duration only.
- SOAP fault text is logged server-side but not returned to clients.
- `.env` is excluded from version control; only `.env.example` is committed.
- The live smoke-test script requests the password with `getpass` and never
  writes it to disk or shell history.
- No credentials are embedded in code, tests, fixtures or documentation.

> **Rotate exposed credentials.** If a NAV password was ever saved in Postman,
> a browser password manager, a script, or a chat message, delete that copy and
> rotate the Windows password. Local tool storage is not an approved secret
> store for this service.

## Authorization

- Every SOAP call is made with the calling user's credentials; there is no
  shared service account for ordinary users.
- The middleware never grants access based on local state. It only reflects what
  NAV returns.
- Before approve/reject, the order must appear in the caller's pending list. If
  it does not, the service returns `404` and does not call NAV.
- NAV then performs its own authorization and workflow checks. The middleware
  does not replicate or override them.
- Approvals are whole-order only. There is no line-level action endpoint.

## Transport

- Put the API behind TLS (nginx, Caddy, an ingress controller, or equivalent).
  Never expose plain HTTP to the Flutter client outside local development.
- Set `ROOT_PATH` when serving under a path prefix, and preserve
  `X-Forwarded-For` so rate limiting sees real client IPs. Uvicorn trusts
  forwarded headers from `127.0.0.1` by default; set `FORWARDED_ALLOW_IPS`
  explicitly when the proxy is elsewhere.
- NAV may be exposed over internal HTTP in the current environment. NTLM over
  HTTP does not transmit the password directly, but the approval traffic is
  still unencrypted. Prefer HTTPS for NAV and keep `NAV_VERIFY_SSL=true`.
- Set `NAV_CA_BUNDLE` for a private CA rather than disabling verification.
- `NAV_VERIFY_SSL=false` is intended only for controlled development and emits a
  warning at startup.

## HTTP hardening

- `CORS_ORIGINS` is empty by default. Add only the exact browser origins that
  need access; Flutter mobile clients do not need CORS.
- `TRUSTED_HOSTS` defaults to `["*"]`. Restrict it to the deployed hostnames.
- `DOCS_ENABLED=false` removes `/docs`, `/redoc` and `/openapi.json` in
  production if the schema should not be public.
- `DEBUG=false` outside development. Enabling reload in production is unsafe.
- Request bodies are validated by Pydantic; order numbers are restricted to
  `[A-Za-z0-9._-]{1,20}`.
- SOAP responses are parsed with `defusedxml`, and oversized responses are
  rejected.
- Error responses expose stable codes and safe messages, not stack traces or raw
  SOAP XML.

## Threat considerations

| Threat | Control |
| --- | --- |
| Credential theft from the API host | Encrypted, in-memory only; no database; no plaintext logs; OS access controls |
| Token theft from a client | Short idle TTL, absolute lifetime, logout, secure client storage |
| Token guessing | 256-bit random tokens, hash-only storage, rate-limited login |
| Credential stuffing | Per-IP + identity login throttling; NAV account lockout policies also apply |
| Horizontal privilege escalation | Per-user NTLM; NAV authorization on every call; pending-list check before actions |
| Bypassing NAV workflow | No local approval logic; NAV is the final authority |
| Partial/incomplete financial data | Fail-closed list loading |
| Double approval after a timeout | No automatic retries for approve/reject; clients refresh before retrying |
| Information leakage via errors | Generic SOAP errors; raw details only in server logs |
| Oversized or malicious XML | `defusedxml`, response size cap, namespace-aware parsing |
| Cross-site requests from browsers | CORS disabled by default; trusted host restrictions |
| Shared-account abuse | No shared service identity for users; visible per-user audit trail in NAV |

## Known limitations

- The API necessarily sees the user's plaintext password transiently to perform
  NTLM. This is inherent to per-user NTLM without Windows delegation.
- Passwords are held in process memory for the session lifetime, encrypted at
  rest in memory. A full process memory compromise could expose them.
- Sessions are process-local, so the service must run as a single worker until a
  shared encrypted store is added.
- The login rate limiter is also process-local. Add proxy-level rate limiting for
  defense in depth.
- There is no token refresh or device management; revocation is per token or via
  restart.

## Operational checklist

- [ ] TLS terminates in front of the API; HTTP is internal only.
- [ ] `SESSION_ENCRYPTION_KEY` is unique, backed up securely, and not committed.
- [ ] `.env` permissions restrict read access to the service account.
- [ ] `DEBUG=false`, `DOCS_ENABLED` set deliberately, `TRUSTED_HOSTS` restricted.
- [ ] `NAV_VERIFY_SSL=true` (or a valid `NAV_CA_BUNDLE`).
- [ ] Failed-login alerts and 5xx alerts are configured.
- [ ] The service runs as an unprivileged OS user.
- [ ] Dependency updates are applied after running the test suite.
- [ ] Any credentials previously saved in Postman or other tools are rotated.
- [ ] A logout/restart procedure is documented for suspected token compromise.

## Reporting a security issue

Do not open a public issue with credentials, tokens, internal hostnames or order
data. Report the issue through the organization's internal security channel and
include the `X-Request-ID` from the affected response, never the password.
