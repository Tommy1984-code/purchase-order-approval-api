from app.core.exceptions import AppError


def with_order_context(exc: AppError, order_no: str) -> AppError:
    """Attach the Purchase Order number to an error raised while loading it."""
    details = dict(exc.details) if isinstance(exc.details, dict) else {}
    details["order_no"] = order_no
    exc.details = details
    if order_no not in exc.message:
        exc.message = f"{exc.message} (Purchase Order {order_no})"
    return exc
