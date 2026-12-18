from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

InvoiceStatus = Literal["not_invoiced", "partially_invoiced", "fully_invoiced"]


def _parse_text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _as_decimal(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("invalid decimal value") from exc


def _as_decimal_or_zero(value: object) -> Decimal:
    """Display-only numbers, so missing or bad input must not fail the order."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return Decimal("0")
    try:
        return _as_decimal(value)
    except ValueError:
        return Decimal("0")


def _normalize_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        raise ValueError("must include a timezone offset")
    return value.astimezone(UTC)


def _blank_to_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _format_utc(value: datetime) -> str:
    """Serialize as UTC with a ``Z`` suffix, the shape NAV returns."""
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


class ReleasedOrderSummary(BaseModel):
    model_config = ConfigDict(extra="ignore")

    order_no: str
    vendor: str
    approved_on: datetime
    total_amount: Decimal

    @field_validator("order_no", "vendor", mode="before")
    @classmethod
    def parse_text(cls, value: object) -> str:
        return _parse_text(value)

    @field_validator("total_amount", mode="before")
    @classmethod
    def parse_total_amount(cls, value: object) -> Decimal:
        return _as_decimal(value)

    @field_validator("approved_on", mode="after")
    @classmethod
    def normalize_approved_on(cls, value: datetime) -> datetime:
        normalized = _normalize_utc(value)
        if normalized is None:  # pragma: no cover - required field
            raise ValueError("approved_on is required")
        return normalized

    @field_serializer("total_amount")
    def serialize_total_amount(self, value: Decimal) -> float:
        return float(value)

    @field_serializer("approved_on")
    def serialize_approved_on(self, value: datetime) -> str:
        return _format_utc(value)


class ReleasedApproval(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sequence: int = Field(ge=1)
    approver: str
    status: str
    approved_on: datetime | None = None

    @field_validator("approver", "status", mode="before")
    @classmethod
    def parse_text(cls, value: object) -> str:
        return _parse_text(value)

    @field_validator("approved_on", mode="before")
    @classmethod
    def parse_optional_timestamp(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("approved_on", mode="after")
    @classmethod
    def normalize_approved_on(cls, value: datetime | None) -> datetime | None:
        return _normalize_utc(value)

    @field_serializer("approved_on")
    def serialize_approved_on(self, value: datetime | None) -> str | None:
        return _format_utc(value) if value is not None else None


class ReleasedOrderLine(BaseModel):
    model_config = ConfigDict(extra="ignore")

    line_no: int = Field(ge=1)
    type: str = "Item"
    item_no: str
    description: str
    unit_of_measure: str = ""
    location_code: str = ""
    quantity: Decimal
    quantity_received: Decimal = Decimal("0")
    quantity_invoiced: Decimal = Decimal("0")
    quantity_remaining: Decimal = Decimal("0")
    unit_cost: Decimal = Decimal("0")
    amount_including_vat: Decimal
    invoice_status: InvoiceStatus = "not_invoiced"

    @field_validator(
        "type",
        "item_no",
        "description",
        "unit_of_measure",
        "location_code",
        mode="before",
    )
    @classmethod
    def parse_text(cls, value: object) -> str:
        return _parse_text(value)

    @field_validator("quantity", "amount_including_vat", mode="before")
    @classmethod
    def parse_required_decimal(cls, value: object) -> Decimal:
        return _as_decimal(value)

    @field_validator(
        "quantity_received",
        "quantity_invoiced",
        "unit_cost",
        mode="before",
    )
    @classmethod
    def parse_optional_decimal(cls, value: object) -> Decimal:
        return _as_decimal_or_zero(value)

    @model_validator(mode="after")
    def compute_invoice_state(self) -> "ReleasedOrderLine":
        remaining = self.quantity - self.quantity_invoiced
        self.quantity_remaining = max(remaining, Decimal("0"))

        if self.quantity_invoiced <= 0:
            self.invoice_status = "not_invoiced"
        elif self.quantity_invoiced < self.quantity:
            self.invoice_status = "partially_invoiced"
        else:
            self.invoice_status = "fully_invoiced"
        return self

    @field_serializer(
        "quantity",
        "quantity_received",
        "quantity_invoiced",
        "quantity_remaining",
        "unit_cost",
        "amount_including_vat",
    )
    def serialize_decimal(self, value: Decimal) -> float:
        return float(value)


class ReleasedOrderHeader(BaseModel):
    model_config = ConfigDict(extra="ignore")

    order_no: str
    vendor: str
    posting_date: date
    status: str
    approved_on: datetime
    total_amount: Decimal
    lines_total: int = Field(ge=0)
    approvals: list[ReleasedApproval] = Field(default_factory=list)

    @field_validator("order_no", "vendor", "status", mode="before")
    @classmethod
    def parse_text(cls, value: object) -> str:
        return _parse_text(value)

    @field_validator("total_amount", mode="before")
    @classmethod
    def parse_total_amount(cls, value: object) -> Decimal:
        return _as_decimal(value)

    @field_validator("approved_on", mode="after")
    @classmethod
    def normalize_approved_on(cls, value: datetime) -> datetime:
        normalized = _normalize_utc(value)
        if normalized is None:  # pragma: no cover - required field
            raise ValueError("approved_on is required")
        return normalized

    @field_serializer("total_amount")
    def serialize_total_amount(self, value: Decimal) -> float:
        return float(value)

    @field_serializer("approved_on")
    def serialize_approved_on(self, value: datetime) -> str:
        return _format_utc(value)


class ReleasedOrder(ReleasedOrderHeader):
    lines: list[ReleasedOrderLine] = Field(default_factory=list)


class ReleasedOrderListData(BaseModel):
    total: int
    orders: list[ReleasedOrderSummary]


class ReleasedOrderCountData(BaseModel):
    count: int
