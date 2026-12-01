import uuid
from datetime import timedelta, timezone, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from sqlalchemy.orm import selectinload

from ..model.product import Product, Unit
from ..model.cart_reservation import CartReservation, ReservationStatus
from ..schema.cart_schema import CartUpdateRequest


class ProductRepository:

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_product_by_warehouse_product_id(self, product_id : int, restaurant_id : str) -> Product | None:
        result = await self.db.execute(select(Product).options(selectinload(Product.recipe_datas)).where(
            Product.warehouse_product_id==product_id, Product.restaurant_id==uuid.UUID(restaurant_id)))
        return result.scalar_one_or_none()

    async def get_all_products(self) -> List[Product]:
        result = await self.db.execute(select(Product).options(selectinload(Product.recipe_datas)))
        return result.scalars().all()

    async def update_product(self, product : Product):
        await self.db.flush()
        await self.db.refresh(product)

    async def create_product(self, name : str, unit : str, restaurant_id : str, product_id : int):
        product_unit = None
        if unit == "g":
            product_unit = Unit.GRAM
        if unit == "kg":
            product_unit = Unit.KILOGRAM
        if unit == "ml":
            product_unit = Unit.MILLILITER
        if unit == "l":
            product_unit = Unit.LITER
        if unit == "piece":
            product_unit = Unit.PIECE
        new_product = Product(
            name=name,
            unit=product_unit,
            restaurant_id=uuid.UUID(restaurant_id),
            warehouse_product_id=product_id
        )
        self.db.add(new_product)
        await self.db.flush()

    async def get_cart_reservation(self, client_id : UUID) -> CartReservation:
        result = await self.db.execute(select(CartReservation).where(
            CartReservation.client_id==client_id, CartReservation.status==ReservationStatus.PENDING))
        return result.scalar_one_or_none()

    async def create_cart(self, data: CartUpdateRequest) -> CartReservation:
        new_cart_reservation = CartReservation(
            client_id=data.client_id,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=2),
            products={}
        )
        self.db.add(new_cart_reservation)
        await self.db.flush()
        new_cart_reservation.products["items"] = data.cart_items
        products_list = []
        for dish in data.cart_items:
            products_list.append(dish)
        new_cart_reservation.products["products"] = products_list
        await self.db.commit()
        await self.db.refresh(new_cart_reservation)
        return new_cart_reservation

    async def update_cart(self, data: CartUpdateRequest):
        cart_reservation = await self.get_cart_reservation(data.client_id)
        if cart_reservation is None:
            await self.create_cart(data)
