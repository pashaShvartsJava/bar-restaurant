import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from sqlalchemy.orm import selectinload

from ..model.product import Product, Unit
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

    async def update_cart(self, data: CartUpdateRequest):
        pass
