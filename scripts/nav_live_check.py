"""Read-only smoke test against the live NAV 2015 PurchaseApprovalAPI.

The script never approves or rejects anything. It verifies the configured
service URL, NTLM authentication for a real user and the JSON contract of the
read operations.

Run from the project root:

    python -m scripts.nav_live_check --domain ABG --username seare.misgana

The password is always requested interactively with getpass and is never
written to disk, logs or shell history.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
from pathlib import Path


def _add_project_root() -> None:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read-only live check of the NAV PurchaseApprovalAPI integration."
    )
    parser.add_argument("--domain", help="Windows domain, for example ABG")
    parser.add_argument("--username", help="NAV/Windows username")
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Maximum number of orders to print (0 means all)",
    )
    parser.add_argument(
        "--count-only",
        action="store_true",
        help="Only call GetPendingApprovalsCount",
    )
    parser.add_argument(
        "--no-lines",
        action="store_true",
        help="Skip printing Purchase Order line details",
    )
    return parser.parse_args()


def _read_identity(args: argparse.Namespace) -> tuple[str, str | None, str]:
    username = args.username or input("NAV username: ").strip()
    if not username:
        raise SystemExit("A username is required")

    domain = args.domain
    if domain is None and "\\" not in username and "@" not in username:
        domain = input("NAV domain (blank if not required): ").strip() or None

    password = getpass.getpass("NAV password: ")
    if not password:
        raise SystemExit("A password is required")
    return username, domain, password


async def _run(args: argparse.Namespace) -> int:
    _add_project_root()

    from pydantic import SecretStr, ValidationError

    from app.core.config import Settings
    from app.schemas.purchase_order import PurchaseOrder
    from app.services.approval_service import ApprovalService
    from app.services.nav_soap_client import NavCredentials, NavSoapClient

    try:
        settings = Settings()
    except ValidationError as exc:
        print("Configuration error. Check .env and the required NAV settings.")
        print(exc)
        return 2

    username, domain, password = _read_identity(args)
    credentials = NavCredentials(
        username=username,
        domain=domain,
        password=SecretStr(password),
    )

    print(f"NAV endpoint: {settings.nav_service_url}")
    print(f"NAV identity: {credentials.nav_identity}")

    client = NavSoapClient(settings)
    service = ApprovalService(client, settings)

    count = await service.get_count(credentials)
    print(f"Pending approvals: {count}")

    if args.count_only or count == 0:
        return 0

    orders: list[PurchaseOrder] = await service.get_pending_orders(credentials)
    selected = orders[: args.limit] if args.limit > 0 else orders

    for order in selected:
        print(
            f"- {order.order_no} | {order.vendor} | {order.posting_date.isoformat()} "
            f"| {order.total_amount} | {order.line_count} line(s)"
        )
        if args.no_lines:
            continue
        for line in order.items:
            print(
                f"    {line.item_no} | {line.description} | qty {line.quantity} "
                f"| {line.amount_including_vat}"
            )

    if args.limit and len(orders) > args.limit:
        print(f"... {len(orders) - args.limit} more order(s) not shown")

    print("Live read-only check completed successfully.")
    return 0


def main() -> int:
    _add_project_root()

    from app.core.exceptions import AppError

    args = _parse_args()
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        print("Cancelled.")
        return 130
    except AppError as exc:
        print(f"NAV check failed: {exc.message} ({exc.error_code})")
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"NAV check failed: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
