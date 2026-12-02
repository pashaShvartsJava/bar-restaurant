import uuid
from datetime import timedelta, timezone, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from sqlalchemy.orm import selectinload

from ..model.product import Product, Unit
from ..model.cart_reservation import CartReservation, ReservationStatus
from ..model.recipe import Recipe
from ..schema.cart_schema import CartUpdateRequest, CartAction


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

    async def get_recipe_by_menu_id(self, dish_id : int) -> Recipe:
        result = await self.db.execute(select(Recipe).options(selectinload(Recipe.recipe_datas)).where(Recipe.menu_id == dish_id))
        return result.scalar_one_or_none()

    async def create_cart(self, data: CartUpdateRequest) -> CartReservation:
        if data.cart_items:
            cart_items = [
                {
                    "dish_id": item.dish_id,
                    "quantity": item.quantity
                } for item in data.cart_items]
        else:
            cart_items = [{
                "dish_id": data.dish_id,
                "quantity": data.quantity
            }]
        demands = {}
        for item in cart_items:
            recipe_demands = await self.get_product_demands(
                item["dish_id"],
                item["quantity"]
            )
            for product_id, quantity in recipe_demands.items():
                demands[product_id] = demands.get(product_id, Decimal("0")) + quantity
        await self.change_product_quantity(demands)
        reserved_products = [
            {
                "product_id": product_id,
                "quantity": str(quantity)
            } for product_id, quantity in demands.items()]
        new_cart_reservation = CartReservation(
            client_id=data.client_id,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=2),
            products={
                "items": cart_items,
                "products": reserved_products
            })
        self.db.add(new_cart_reservation)
        await self.db.flush()
        await self.db.refresh(new_cart_reservation)
        return new_cart_reservation

    async def update_cart(self, data: CartUpdateRequest):
        async with self.db.begin():
            result = await self.db.execute(
                select(CartReservation)
                .where(
                    CartReservation.client_id == data.client_id,
                    CartReservation.status == ReservationStatus.PENDING
                ).with_for_update())
            cart_reservation = result.scalar_one_or_none()
            if cart_reservation is None:
                if data.action == CartAction.ADD:
                    return await self.create_cart(data)
                return None
            cart_items = cart_reservation.products["items"]
            reserved_products = cart_reservation.products["products"]
            if data.action == CartAction.ADD:
                demands = await self.get_product_demands(data.dish_id, data.quantity)
                await self.change_product_quantity(demands)
                item = next((item for item in cart_items if item["dish_id"] == data.dish_id), None)
                if item:
                    item["quantity"] += data.quantity
                else:
                    cart_items.append({
                        "dish_id": data.dish_id,
                        "quantity": data.quantity
                    })
                for product_id, quantity in demands.items():
                    reserved_product = next(
                        (product for product in reserved_products if product["product_id"] == product_id), None)
                    if reserved_product:
                        reserved_product["quantity"] = str(Decimal(reserved_product["quantity"]) + quantity)
                    else:
                        reserved_products.append({
                            "product_id": product_id,
                            "quantity": str(quantity)
                        })
            elif data.action == CartAction.REMOVE:
                item = next((item for item in cart_items if item["dish_id"] == data.dish_id), None)
                if item is None or item["quantity"] < data.quantity:
                    return cart_reservation
                demands = await self.get_product_demands(data.dish_id, data.quantity)
                await self.change_product_quantity(demands, release=True)
                item["quantity"] -= data.quantity
                if item["quantity"] == 0:
                    cart_items.remove(item)
                for product_id, quantity in demands.items():
                    reserved_product = next(
                        (product for product in reserved_products if product["product_id"] == product_id), None)
                    if reserved_product:
                        remaining = (
                                Decimal(reserved_product["quantity"]) - quantity
                        )
                        if remaining <= 0:
                            reserved_products.remove(reserved_product)
                        else:
                            reserved_product["quantity"] = str(remaining)
            elif data.action == CartAction.CLEAR:
                if not reserved_products and not cart_items:
                    return cart_reservation
                demands = {product["product_id"]: Decimal(product["quantity"]) for product in reserved_products}
                await self.change_product_quantity(demands, release=True)
                cart_items.clear()
                reserved_products.clear()
            cart_reservation.products = {
                "items": cart_items,
                "products": reserved_products
            }
            cart_reservation.expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)
            await self.db.refresh(cart_reservation)
            return cart_reservation

    async def get_product_demands(self, dish_id: int, dish_quantity: int) -> dict[int, Decimal]:
        recipe = await self.get_recipe_by_menu_id(dish_id)
        if recipe is None:
            raise HTTPException(404, "Recipe not found")
        demands = {}
        for recipe_data in recipe.recipe_datas:
            product_id = recipe_data.product_id
            quantity = Decimal(str(recipe_data.quantity)) * dish_quantity
            demands[product_id] = demands.get(product_id, Decimal("0")) + quantity
        return demands

    async def change_product_quantity(self, demands: dict[int, Decimal], release: bool = False):
        if not demands:
            return
        result = await self.db.execute(
            select(Product)
            .where(Product.id.in_(sorted(demands.keys())))
            .order_by(Product.id)
            .with_for_update())
        products = {product.id: product for product in result.scalars().all()}
        if len(products) != len(demands):
            raise HTTPException(404, "Product not found")
        if not release:
            for product_id, quantity in demands.items():
                if products[product_id].quantity < quantity:
                    raise HTTPException(409,f"Insufficient quantity for product: {products[product_id].name}")
        for product_id, quantity in demands.items():
            if release:
                products[product_id].quantity += quantity
            else:
                products[product_id].quantity -= quantity
