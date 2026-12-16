from datetime import date
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator


def _as_decimal(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


class OrderLine(BaseModel):
    model_config = ConfigDict(extra="ignore")

    item_no: str
    description: str
    quantity: Decimal
    unit_of_measure: str = ""
    location_code: str = ""
    current_inventory: Decimal = Decimal("0")
    current_unit_cost: Decimal = Decimal("0")
    previous_unit_cost: Decimal = Decimal("0")
    amount_including_vat: Decimal

    @field_validator("unit_of_measure", "location_code", mode="before")
    @classmethod
    def parse_optional_text(cls, value: object) -> str:
        if value is None:
            return ""
        return str(value).strip()

    @field_validator("quantity", "amount_including_vat", mode="before")
    @classmethod
    def parse_decimal(cls, value: object) -> Decimal:
        return _as_decimal(value)

    @field_validator(
        "current_inventory",
        "current_unit_cost",
        "previous_unit_cost",
        mode="before",
    )
    @classmethod
    def parse_inventory(cls, value: object) -> Decimal:
        """Display-only numbers, so bad input must not fail the order."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return Decimal("0")
        try:
            return _as_decimal(value)
        except (InvalidOperation, ValueError):
            return Decimal("0")

    @field_serializer(
        "quantity",
        "current_inventory",
        "current_unit_cost",
        "previous_unit_cost",
        "amount_including_vat",
    )
    def serialize_decimal(self, value: Decimal) -> float:
        return float(value)


class OrderHeader(BaseModel):
    model_config = ConfigDict(extra="ignore")

    order_no: str
    vendor: str
    posting_date: date
    total_amount: Decimal
    line_count: int = Field(ge=0)

    @field_validator("total_amount", mode="before")
    @classmethod
    def parse_total_amount(cls, value: object) -> Decimal:
        return _as_decimal(value)

    @field_serializer("total_amount")
    def serialize_total_amount(self, value: Decimal) -> float:
        return float(value)


class PurchaseOrder(OrderHeader):
    items: list[OrderLine] = Field(default_factory=list)


class OrderCountData(BaseModel):
    count: int


class OrderListData(BaseModel):
    total: int
    orders: list[PurchaseOrder]


class ActionPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    success: bool | None = None
    message: str | None = None
    error: str | None = None

    @field_validator("success", mode="before")
    @classmethod
    def parse_success(cls, value: object) -> object:
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered == "true":
                return True
            if lowered == "false":
                return False
        return value


class ActionResult(BaseModel):
    success: bool
    message: str


class ApprovalData(BaseModel):
    order_no: str
    result: ActionResult


class ApprovalHistoryEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sequence_no: int
    approver_id: str
    status: str

    @field_validator("approver_id", "status", mode="before")
    @classmethod
    def parse_text(cls, value: object) -> str:
        if value is None:
            return ""
        return str(value).strip()


class ApprovalHistory(BaseModel):
    model_config = ConfigDict(extra="ignore")

    order_no: str
    sender_id: str = ""
    approval_history: list[ApprovalHistoryEntry] = Field(default_factory=list)

    @field_validator("sender_id", mode="before")
    @classmethod
    def parse_sender(cls, value: object) -> str:
        if value is None:
            return ""
        return str(value).strip()


class PreviousPurchase(BaseModel):
    model_config = ConfigDict(extra="ignore")

    vendor: str = ""
    item: str = ""
    posting_date: date | None = None
    quantity: Decimal = Decimal("0")
    total_price: Decimal = Decimal("0")

    @field_validator("vendor", "item", mode="before")
    @classmethod
    def parse_text(cls, value: object) -> str:
        if value is None:
            return ""
        return str(value).strip()

    @field_validator("posting_date", mode="before")
    @classmethod
    def parse_posting_date(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("quantity", "total_price", mode="before")
    @classmethod
    def parse_number(cls, value: object) -> Decimal:
        if value is None or (isinstance(value, str) and not value.strip()):
            return Decimal("0")
        try:
            return _as_decimal(value)
        except (InvalidOperation, ValueError):
            return Decimal("0")

    @field_serializer("quantity", "total_price")
    def serialize_decimal(self, value: Decimal) -> float:
        return float(value)


class ItemPurchaseHistory(BaseModel):
    order_no: str
    line_index: int
    previous_purchase: PreviousPurchase | None = None
