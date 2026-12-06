# Operations guide

## Deployment layout

A typical Linux deployment:

```text
Flutter ──HTTPS──▶ nginx / ingress ──HTTP 127.0.0.1──▶ uvicorn (1 worker)
                                                          │
                                                          └──NTLM──▶ NAV SOAP
```

- Run Uvicorn on a loopback or private interface behind a TLS proxy.
- Run exactly **one** worker while sessions are in memory.
- Give the service its own unprivileged OS account.
- Keep the project directory and `.env` readable only by that account.

## Installation

```bash
sudo useradd --system --create-home --shell /usr/sbin/nologin purchase-api
sudo mkdir -p /opt/purchase-approval-backend
sudo chown purchase-api:purchase-api /opt/purchase-approval-backend

sudo -u purchase-api git clone <repository-url> /opt/purchase-approval-backend
cd /opt/purchase-approval-backend

sudo -u purchase-api python3 -m venv .venv
sudo -u purchase-api .venv/bin/pip install --upgrade pip
sudo -u purchase-api .venv/bin/pip install -r requirements.txt

sudo -u purchase-api cp .env.example .env
sudo -u purchase-api python3 -c \
  "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
sudo -u purchase-api chmod 600 .env
```

Edit `.env`:

```dotenv
NAV_BASE_URL=http://navhost:7047
NAV_INSTANCE=MYINSTANCE
NAV_COMPANY=Example Company
SESSION_ENCRYPTION_KEY=<generated-fernet-key>
ENVIRONMENT=production
DEBUG=false
LOG_FORMAT=json
DOCS_ENABLED=false
TRUSTED_HOSTS=["approvals.example.com"]
```

## systemd unit

`/etc/systemd/system/purchase-approval-api.service`:

```ini
[Unit]
Description=Purchase Approval API
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=purchase-api
Group=purchase-api
WorkingDirectory=/opt/purchase-approval-backend
ExecStart=/opt/purchase-approval-backend/.venv/bin/uvicorn \
    app.main:app \
    --host 127.0.0.1 \
    --port 8000 \
    --workers 1 \
    --proxy-headers \
    --forwarded-allow-ips=127.0.0.1 \
    --no-access-log
Restart=on-failure
RestartSec=5
TimeoutStopSec=20

NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=true

StandardOutput=journal
StandardError=journal
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now purchase-approval-api
sudo systemctl status purchase-approval-api
journalctl -u purchase-approval-api -f
```

The application reads `.env` from its working directory. Do not put secrets in
the unit file or in shell history.

## Reverse proxy (nginx)

```nginx
server {
    listen 443 ssl;
    http2 on;
    server_name approvals.example.com;

    ssl_certificate     /etc/ssl/certs/approvals.pem;
    ssl_certificate_key /etc/ssl/private/approvals.key;

    client_max_body_size 64k;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_connect_timeout 5s;
        proxy_read_timeout 60s;
    }
}
```

Keep `proxy_read_timeout` above the NAV read timeout plus line-loading time. If
a large pending list regularly takes longer than 60 seconds, raise
`NAV_MAX_CONCURRENCY`, reduce the number of pending orders, or increase both the
NAV and proxy timeouts.

Set `ROOT_PATH` only when the API is served under a path prefix, for example
`/approvals-api`.

## Health checks and monitoring

| Check | Endpoint | Notes |
| --- | --- | --- |
| Liveness | `GET /api/v1/health` | Public, no NAV call |
| NAV connectivity | `GET /api/v1/health/connection` | Requires a user token; do not use a shared account |

Use the liveness endpoint for the load balancer and process supervisor. Monitor
NAV reachability indirectly through SOAP error rates, or with an authenticated
synthetic check using a dedicated test account if policy allows.

Watch these log fields (`LOG_FORMAT=json`):

- `status_code` at 5xx
- `error_code` for `UPSTREAM_TIMEOUT`, `UPSTREAM_ERROR`, `INVALID_UPSTREAM_RESPONSE`
- `duration_ms` for NAV latency trends
- `identity` to identify a specific user's failing calls
- `request_id` to correlate a client report with server logs

Suggested alerts:

- 5xx rate above 1% for 5 minutes
- `UPSTREAM_TIMEOUT` or `SERVICE_UNAVAILABLE` sustained for several minutes
- spike in `429` responses (credential stuffing or a misconfigured client)
- repeated `REAUTH_REQUIRED` for one identity (expired or changed password)

## Routine operations

### Restart

```bash
sudo systemctl restart purchase-approval-api
```

All sessions are invalidated; users must log in again. This is expected.

### Upgrade

```bash
cd /opt/purchase-approval-backend
sudo -u purchase-api .venv/bin/pip install -r requirements.txt
sudo -u purchase-api .venv/bin/pytest
sudo systemctl restart purchase-approval-api
curl -fsS http://127.0.0.1:8000/api/v1/health
```

For a controlled integration check after changing NAV or network configuration:

```bash
sudo -u purchase-api .venv/bin/python -m scripts.nav_live_check \
  --domain EXAMPLE --username <test-user>
```

The script is read-only and never approves orders.

### Rotate the session encryption key

Generate a new Fernet key, update `.env`, and restart. Existing sessions become
unreadable and users log in again. Deleting the key is equivalent to a global
logout.

### Backup

There is no application database. Back up:

- `.env` (securely, it contains the Fernet key)
- the deployed revision or repository reference
- proxy and systemd configuration

Do not back up or copy process memory or session state.

## Troubleshooting

| Symptom | Likely cause | Action |
| --- | --- | --- |
| Login `401 INVALID_CREDENTIALS` | Wrong password, wrong domain format, locked account, NTLM blocked | Verify the identity in the NAV client; check domain (`DOMAIN\user` or `user@domain`); check account lockout |
| Login `403 UNAUTHORIZED` | User cannot call the codeunit | Grant NAV permission or use an authorized account |
| Login `429 RATE_LIMITED` | Five failures in the window | Wait for `Retry-After`; fix the credentials or client retry loop |
| `401 REAUTH_REQUIRED` | Password changed/expired during the session | Log in again; token has already been revoked |
| `401 SESSION_EXPIRED` immediately | Service restarted, idle/absolute timeout, or logout | Log in again |
| `404 ORDER_NOT_FOUND` | Not pending for this user, already approved/rejected elsewhere, or not assigned | Refresh the pending list |
| `403 UNAUTHORIZED` on approve | NAV workflow does not allow this user to approve this order | Verify in NAV; do not bypass |
| `409 BUSINESS_ERROR` | Document closed, invalid state, workflow rejection | Refresh the order; show NAV's message |
| `422 VALIDATION_ERROR` | Bad JSON, missing password, unsafe order number | Inspect `details` |
| `502 UPSTREAM_ERROR` | NAV SOAP fault, wrong namespace/parameter, codeunit not published, HTTP 500 | Check NAV service and the WSDL; inspect server logs for the fault |
| `502 INVALID_UPSTREAM_RESPONSE` | Unexpected XML/JSON shape, missing fields | Compare the NAV response with the documented contract; check for a NAV customization |
| `503 SERVICE_UNAVAILABLE` | DNS, firewall, NAV stopped, TLS verification failure | Test connectivity from the API host; check `NAV_VERIFY_SSL` and CA bundle |
| `504 UPSTREAM_TIMEOUT` | NAV slow or overloaded | Check NAV load, raise `NAV_READ_TIMEOUT` or lower concurrency |
| `500 INTERNAL_ERROR` | Unexpected bug | Find `X-Request-ID` in logs and inspect the traceback |
| Service exits at startup | Missing/invalid `.env`, invalid Fernet key, wrong working directory | Run `python -c "from app.core.config import get_settings; print(get_settings())"` in the project directory |

Useful direct checks on the API host:

```bash
# DNS and port
getent hosts navhost
curl -v --ntlm -u 'EXAMPLE\user' \
  'http://navhost:7047/MYINSTANCE/WS/Example%20Company/Codeunit/PurchaseApprovalAPI?wsdl'

# Application health
curl -fsS http://127.0.0.1:8000/api/v1/health
```

Do not paste real passwords into shell history. Use `curl --ntlm -u` only in a
controlled session, or prefer the read-only Python script with `getpass`.

## Scaling

The only intentionally stateful component is `SessionManager`. To run multiple
workers or replicas:

1. Replace `SessionManager` with a shared encrypted store (for example Redis).
2. Preserve the same token hashing, idle/absolute TTLs and revocation behavior.
3. Keep the per-process rate limiter or move it to the shared store/proxy.
4. Start multiple Uvicorn workers only after sessions are shared.

NAV concurrency is a second limit. `NAV_MAX_CONCURRENCY` is per process. With
multiple processes, the total load on NAV is the sum across processes; size it
against NAV capacity.

## Windows deployment

The service runs on Windows as well:

```powershell
py -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python run.py
```

For a production service, use WinSW or NSSM to run Uvicorn as a dedicated
account, terminate TLS in IIS or nginx, and restrict `.env` ACLs to that account.
`requests-ntlm` uses the platform security provider on Windows and `pyspnego`
on Linux; both paths are supported.
