import re
from datetime import datetime
from decimal import Decimal
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.models.product import StockMovementReason

SKU_REGEX = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,62}[A-Z0-9]$")
ALLOWED_CURRENCIES = {"INR", "USD", "EUR", "GBP"}
MAX_PRICE = Decimal("9999999999.99")


def _validate_money_decimal(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError("Price must be a finite decimal number.")
    if value <= Decimal("0"):
        raise ValueError("Price must be strictly greater than zero.")
    if value > MAX_PRICE:
        raise ValueError(f"Price must not exceed {MAX_PRICE}.")
    exp = value.as_tuple().exponent
    if isinstance(exp, int) and exp < -2:
        raise ValueError("Price cannot have more than 2 decimal places.")
    return value.quantize(Decimal("0.01"))


def _normalize_sku(value: str) -> str:
    normalized = value.strip().upper()
    if len(normalized) < 2 or len(normalized) > 64 or not SKU_REGEX.match(normalized):
        raise ValueError(
            "SKU must be 2-64 characters using uppercase letters, digits, '_', or '-'."
        )
    return normalized


def _validate_currency(value: str) -> str:
    normalized = value.strip().upper()
    if normalized not in ALLOWED_CURRENCIES:
        allowed = ", ".join(sorted(ALLOWED_CURRENCIES))
        raise ValueError(f"Unsupported currency '{value}'. Allowed ISO codes: {allowed}.")
    return normalized


class ProductCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=2000)
    sku: str = Field(..., min_length=2, max_length=64)
    price: Decimal = Field(..., allow_inf_nan=False)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    stock_quantity: int = Field(default=0, ge=0, le=1_000_000_000)
    category: str = Field(..., min_length=2, max_length=64)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        clean = v.strip()
        if len(clean) < 2 or len(clean) > 120:
            raise ValueError("Product name must be 2-120 characters.")
        return clean

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        clean = v.strip()
        return clean if clean else None

    @field_validator("sku")
    @classmethod
    def validate_sku(cls, v: str) -> str:
        return _normalize_sku(v)

    @field_validator("price")
    @classmethod
    def validate_price(cls, v: Decimal) -> Decimal:
        return _validate_money_decimal(v)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        return _validate_currency(v)

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        clean = v.strip()
        if len(clean) < 2 or len(clean) > 64:
            raise ValueError("Category must be 2-64 characters.")
        return clean


class ProductUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=2000)
    sku: Optional[str] = Field(default=None, min_length=2, max_length=64)
    price: Optional[Decimal] = Field(default=None, allow_inf_nan=False)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    stock_quantity: Optional[int] = Field(default=None, ge=0, le=1_000_000_000)
    category: Optional[str] = Field(default=None, min_length=2, max_length=64)
    is_active: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        clean = v.strip()
        if len(clean) < 2 or len(clean) > 120:
            raise ValueError("Product name must be 2-120 characters.")
        return clean

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        clean = v.strip()
        return clean if clean else None

    @field_validator("sku")
    @classmethod
    def validate_sku(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_sku(v) if v is not None else None

    @field_validator("price")
    @classmethod
    def validate_price(cls, v: Optional[Decimal]) -> Optional[Decimal]:
        return _validate_money_decimal(v) if v is not None else None

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, v: Optional[str]) -> Optional[str]:
        return _validate_currency(v) if v is not None else None

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        clean = v.strip()
        if len(clean) < 2 or len(clean) > 64:
            raise ValueError("Category must be 2-64 characters.")
        return clean


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: Optional[str] = None
    sku: str
    price: Decimal
    currency: str
    stock_quantity: int
    category: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ProductListResponse(BaseModel):
    items: list[ProductResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class StockAdjustmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delta: int = Field(..., ge=-1_000_000, le=1_000_000)
    reason: StockMovementReason

    @field_validator("delta")
    @classmethod
    def validate_nonzero_delta(cls, v: int) -> int:
        if v == 0:
            raise ValueError("Stock adjustment delta cannot be zero.")
        return v


class StockMovementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    quantity_delta: int
    reason: StockMovementReason
    created_at: datetime


class StockMovementListResponse(BaseModel):
    product_id: int
    items: list[StockMovementResponse]
    total: int


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    database: str
