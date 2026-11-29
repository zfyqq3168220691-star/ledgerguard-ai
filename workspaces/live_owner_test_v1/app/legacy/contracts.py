"""Strict import contracts. All monetary values cross the API as decimal strings."""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Quantity = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=4)]
Money = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=4)]
Identifier = Annotated[str, Field(min_length=1, max_length=120)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class TaskInput(StrictModel):
    name: Annotated[str, Field(min_length=1, max_length=160)]
    organization_id: Identifier
    warehouse_id: Identifier
    period_start: date
    period_end: date
    timezone: str = "America/Los_Angeles"

    @model_validator(mode="after")
    def valid_period(self):
        if self.period_end < self.period_start:
            raise ValueError("period_end must be on or after period_start")
        try:
            ZoneInfo(self.timezone)
        except (KeyError, ValueError) as exc:
            raise ValueError("Unknown IANA timezone") from exc
        return self


class Scoped(StrictModel):
    organization_id: Identifier
    warehouse_id: Identifier


class ServiceOrder(Scoped):
    sho_id: Identifier
    fee_type_code: Identifier
    status: Literal["DONE", "NEW", "PROCESSING", "INVALID", "ALL_CANCELLED", "CANCELLED", "REJECTED"]
    requested_at: datetime

    @field_validator("requested_at")
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None:
            raise ValueError("Timestamp requires UTC offset")
        return value


class ServiceOrderLine(StrictModel):
    line_id: Identifier
    sho_id: Identifier
    sku: Identifier
    sku_qty: Quantity
    fee_qty: Quantity


class RateCard(Scoped):
    rate_id: Identifier
    fee_type_code: Identifier
    unit: Identifier
    currency: Identifier
    unit_price: Money
    effective_from: date | None = None
    effective_to: date | None = None

    @model_validator(mode="after")
    def dates(self):
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("Invalid rate validity period")
        return self


class WmsOperation(Scoped):
    operation_id: Identifier
    sho_id: Identifier
    sku: Identifier
    fee_type_code: Identifier
    status: Literal["DONE", "NEW", "PROCESSING", "INVALID", "ALL_CANCELLED", "CANCELLED", "REJECTED"]
    completed_qty: Quantity | None = None
    completed_at: datetime | None = None
    note: Annotated[str, Field(max_length=4000)] = ""

    @field_validator("completed_at")
    @classmethod
    def aware(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("Timestamp requires UTC offset")
        return value


class FeeCharge(Scoped):
    charge_id: Identifier
    sho_id: str | None = None
    operation_id: str | None = None
    sku: Identifier
    fee_description: Identifier
    fee_type_code: str | None = None
    fee_qty: Quantity
    unit: Identifier
    unit_price: Money
    amount_ex_tax: Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=2)]
    currency: Identifier
    charge_date: date
    is_invoiced: bool
    note: Annotated[str, Field(max_length=4000)] = ""


class ReviewInput(StrictModel):
    decision: Literal["CONFIRMED", "DISMISSED", "NEED_MORE_EVIDENCE"]
    note: Annotated[str, Field(min_length=1, max_length=4000)]
    reviewer_alias: Annotated[str, Field(min_length=1, max_length=120)]
    finding_id: str | None = None


TABLES = {"service_orders": (ServiceOrder, "sho_id"),
          "service_order_lines": (ServiceOrderLine, "line_id"),
          "rate_cards": (RateCard, "rate_id"),
          "wms_operations": (WmsOperation, "operation_id"),
          "fee_charges": (FeeCharge, "charge_id")}
