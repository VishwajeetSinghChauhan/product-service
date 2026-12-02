from typing import Optional
from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.core.security import require_internal_service
from app.database import get_db
from app.schemas.product import (
    ProductCreate,
    ProductListResponse,
    ProductResponse,
    ProductUpdate,
    StockAdjustmentRequest,
    StockMovementListResponse,
    StockMovementResponse,
)
from app.services import product_service

router = APIRouter(prefix="/api/v1/products", tags=["Products"])


@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_internal_service)],
    summary="Create product (internal token required)",
)
def create_product(
    payload: ProductCreate,
    db: Session = Depends(get_db),
) -> ProductResponse:
    product = product_service.create_product(db, payload)
    return ProductResponse.model_validate(product)


@router.get(
    "",
    response_model=ProductListResponse,
    summary="List products with pagination (public)",
)
def list_products(
    page: int = Query(default=1, ge=1, le=10_000),
    page_size: int = Query(default=20, ge=1, le=100),
    category: Optional[str] = Query(default=None, min_length=1, max_length=64),
    active_only: Optional[bool] = Query(default=None),
    db: Session = Depends(get_db),
) -> ProductListResponse:
    items, total, total_pages = product_service.list_products(
        db=db,
        page=page,
        page_size=page_size,
        category=category,
        active_only=active_only,
    )
    return ProductListResponse(
        items=[ProductResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Retrieve product details (public)",
)
def get_product(
    product_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
) -> ProductResponse:
    product = product_service.get_product_by_id(db, product_id)
    return ProductResponse.model_validate(product)


@router.patch(
    "/{product_id}",
    response_model=ProductResponse,
    dependencies=[Depends(require_internal_service)],
    summary="Update product fields (internal token required)",
)
def update_product(
    payload: ProductUpdate,
    product_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
) -> ProductResponse:
    product = product_service.update_product(db, product_id, payload)
    return ProductResponse.model_validate(product)


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_internal_service)],
    summary="Delete product (internal token required)",
)
def delete_product(
    product_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
) -> None:
    product_service.delete_product(db, product_id)


@router.post(
    "/{product_id}/stock",
    response_model=ProductResponse,
    dependencies=[Depends(require_internal_service)],
    summary="Atomically adjust inventory and record movement history (internal token required)",
)
def adjust_stock(
    payload: StockAdjustmentRequest,
    product_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
) -> ProductResponse:
    product = product_service.adjust_product_stock(db, product_id, payload)
    return ProductResponse.model_validate(product)


@router.get(
    "/{product_id}/stock-movements",
    response_model=StockMovementListResponse,
    dependencies=[Depends(require_internal_service)],
    summary="List stock movement audit history for a product (internal token required)",
)
def get_stock_movements(
    product_id: int = Path(..., ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> StockMovementListResponse:
    items, total = product_service.list_stock_movements(db, product_id, limit=limit)
    return StockMovementListResponse(
        product_id=product_id,
        items=[StockMovementResponse.model_validate(m) for m in items],
        total=total,
    )
