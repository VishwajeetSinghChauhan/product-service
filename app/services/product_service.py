import math
from typing import Optional
from fastapi import HTTPException, status
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.product import Product, StockMovement
from app.schemas.product import (
    ProductCreate,
    ProductUpdate,
    StockAdjustmentRequest,
)


def create_product(db: Session, payload: ProductCreate) -> Product:
    existing = db.query(Product).filter(func.upper(Product.sku) == payload.sku).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Product with SKU '{payload.sku}' already exists.",
        )

    product = Product(
        name=payload.name,
        description=payload.description,
        sku=payload.sku,
        price=payload.price,
        currency=payload.currency,
        stock_quantity=payload.stock_quantity,
        category=payload.category,
        is_active=payload.is_active,
    )

    try:
        db.add(product)
        db.commit()
        db.refresh(product)
        return product
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Product with SKU '{payload.sku}' already exists.",
        )


def list_products(
    db: Session,
    page: int,
    page_size: int,
    category: Optional[str] = None,
    active_only: Optional[bool] = None,
) -> tuple[list[Product], int, int]:
    query = db.query(Product)
    if active_only is not None:
        query = query.filter(Product.is_active == active_only)
    if category:
        query = query.filter(Product.category == category.strip())

    total = query.count()
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 0
    items = (
        query.order_by(Product.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return items, total, total_pages


def get_product_by_id(db: Session, product_id: int) -> Product:
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product with id={product_id} was not found.",
        )
    return product


def update_product(db: Session, product_id: int, payload: ProductUpdate) -> Product:
    product = get_product_by_id(db, product_id)

    if payload.sku is not None and payload.sku != product.sku:
        conflict = (
            db.query(Product)
            .filter(func.upper(Product.sku) == payload.sku, Product.id != product.id)
            .first()
        )
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Product with SKU '{payload.sku}' already exists.",
            )
        product.sku = payload.sku

    if payload.name is not None:
        product.name = payload.name
    if "description" in payload.model_fields_set:
        product.description = payload.description
    if payload.price is not None:
        product.price = payload.price
    if payload.currency is not None:
        product.currency = payload.currency
    if payload.stock_quantity is not None:
        product.stock_quantity = payload.stock_quantity
    if payload.category is not None:
        product.category = payload.category
    if payload.is_active is not None:
        product.is_active = payload.is_active

    try:
        db.commit()
        db.refresh(product)
        return product
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Product update violates uniqueness or inventory constraints.",
        )


def delete_product(db: Session, product_id: int) -> None:
    product = get_product_by_id(db, product_id)
    db.delete(product)
    db.commit()


def adjust_product_stock(
    db: Session, product_id: int, payload: StockAdjustmentRequest
) -> Product:
    """Atomically updates stock_quantity and inserts a StockMovement audit row in one transaction.

    The conditional WHERE clause acquires a row-level lock on PostgreSQL and guarantees
    stock_quantity + delta >= 0 without lost updates under concurrent requests.
    """
    stmt = (
        update(Product)
        .where(Product.id == product_id, Product.stock_quantity + payload.delta >= 0)
        .values(
            stock_quantity=Product.stock_quantity + payload.delta,
            updated_at=func.now(),
        )
    )
    try:
        result = db.execute(stmt)
        if result.rowcount == 0:
            db.rollback()
            exists = db.query(Product.id).filter(Product.id == product_id).first()
            if not exists:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Product with id={product_id} was not found.",
                )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Insufficient stock for requested adjustment.",
            )

        movement = StockMovement(
            product_id=product_id,
            quantity_delta=payload.delta,
            reason=payload.reason.value,
        )
        db.add(movement)
        db.commit()
    except HTTPException:
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Stock adjustment violated database integrity constraints.",
        )

    return get_product_by_id(db, product_id)


def list_stock_movements(
    db: Session, product_id: int, limit: int = 50
) -> tuple[list[StockMovement], int]:
    get_product_by_id(db, product_id)
    base_query = db.query(StockMovement).filter(StockMovement.product_id == product_id)
    total = base_query.count()
    items = (
        base_query.order_by(StockMovement.created_at.desc(), StockMovement.id.desc())
        .limit(limit)
        .all()
    )
    return items, total
