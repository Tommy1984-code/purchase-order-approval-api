from datetime import date
from decimal import Decimal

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
    amount_including_vat: Decimal

    @field_validator("quantity", "amount_including_vat", mode="before")
    @classmethod
    def parse_decimal(cls, value: object) -> Decimal:
        return _as_decimal(value)

    @field_serializer("quantity", "amount_including_vat")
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
