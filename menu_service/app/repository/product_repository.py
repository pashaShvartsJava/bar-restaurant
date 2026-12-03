import uuid
from datetime import timedelta, timezone, datetime
from decimal import Decimal
from uuid import UUID

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from sqlalchemy.orm import selectinload

from ..dependencies.order_dependencies import send_order_items_to_order_service
from ..model import Menu
from ..model.menu import DishStatus
from ..model.processed_events import ProcessedEvent
from ..model.product import Product, Unit
from ..model.cart_reservation import CartReservation, ReservationStatus
from ..model.recipe import Recipe
from ..model.recipe_data import RecipeData
from ..schema.cart_schema import CartUpdateRequest, CartAction, CartCheckoutRequest
from ..schema.order_schema import RecipeProductDto, OrderItemDTO, ListOrderDTO, ListOrderGuestDTO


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

    async def is_event_processed(self, event_id) -> bool:
        result = await self.db.execute(
            select(ProcessedEvent.id).where(ProcessedEvent.event_id == event_id)
        )
        return result.scalar_one_or_none() is not None

    async def mark_event_processed(self, event_id) -> None:
        self.db.add(ProcessedEvent(event_id=event_id))
        await self.db.flush()

    async def create_cart(self, data: CartUpdateRequest, restaurant_id: UUID,) -> CartReservation:
        if data.action != CartAction.ADD:
            raise HTTPException(400, "create_cart called for non-ADD action")
        if data.cart_items:
            cart_items = [
                {
                    "dish_id": item.dish_id,
                    "quantity": item.quantity,
                } for item in data.cart_items]
        else:
            cart_items = [{
                "dish_id": data.dish_id,
                "quantity": data.quantity
            }]
        dish_ids = sorted({int(item["dish_id"]) for item in cart_items})
        dishes_result = await self.db.execute(
            select(Menu)
            .where(
                Menu.id.in_(dish_ids),
                Menu.restaurant_id == restaurant_id,
            )
        )
        dishes = {dish.id: dish for dish in dishes_result.scalars().all()}
        if len(dishes) != len(dish_ids):
            raise HTTPException(404, "Dish not found in this restaurant")
        for dish in dishes.values():
            if dish.dish_status != DishStatus.AVAILABLE:
                raise HTTPException(409, f"Dish '{dish.dish_name}' is unavailable")
        demands: dict[int, Decimal] = {}
        for item in cart_items:
            recipe_demands = await self.get_product_demands(
                item["dish_id"],
                item["quantity"],
                restaurant_id
            )
            for product_id, quantity in recipe_demands.items():
                demands[product_id] = demands.get(product_id, Decimal("0")) + quantity
        await self.change_product_quantity(restaurant_id, demands)
        reserved_products = [{"product_id": product_id, "quantity": str(quantity)} for product_id, quantity in demands.items()]
        new_cart_reservation = CartReservation(
            client_id=data.client_id,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=2),
            status=ReservationStatus.PENDING,
            products={
                "items": cart_items,
                "products": reserved_products,
            },
            restaurant_id=restaurant_id
        )
        self.db.add(new_cart_reservation)
        try:
            async with self.db.begin_nested():
                await self.db.flush()
        except IntegrityError:
            result = await self.db.execute(
                select(CartReservation)
                .where(
                    CartReservation.client_id == data.client_id,
                    CartReservation.status == ReservationStatus.PENDING,
                    CartReservation.restaurant_id == restaurant_id,
                )
                .with_for_update())
            existing_cart = result.scalar_one_or_none()
            if existing_cart is None:
                raise HTTPException(409, "Cart conflict, retry")
            return existing_cart
        await self.db.refresh(new_cart_reservation)
        return new_cart_reservation

    async def update_cart(self, data: CartUpdateRequest, restaurant_id: UUID,):
        async with self.db.begin():
            if await self.is_event_processed(data.event_id):
                return None
            result = await self.db.execute(
                select(CartReservation)
                .where(
                    CartReservation.client_id == data.client_id,
                    CartReservation.status == ReservationStatus.PENDING,
                    CartReservation.restaurant_id == restaurant_id,
                )
                .with_for_update())
            cart_reservation = result.scalar_one_or_none()
            if cart_reservation is None:
                if data.action != CartAction.ADD:
                    await self.mark_event_processed(data.event_id)
                    return None
                cart_reservation = await self.create_cart(data, restaurant_id)
                await self.mark_event_processed(data.event_id)
                return cart_reservation
            now = datetime.now(timezone.utc)
            if cart_reservation.expires_at and cart_reservation.expires_at <= now:
                expired_demands = {
                    int(p["product_id"]): Decimal(p["quantity"])
                    for p in cart_reservation.products.get("products", [])
                }
                if expired_demands:
                    await self.change_product_quantity(
                        restaurant_id,
                        expired_demands,
                        release=True)
                cart_reservation.status = ReservationStatus.EXPIRED
                await self.db.flush()
                if data.action != CartAction.ADD:
                    await self.mark_event_processed(data.event_id)
                    return None
                cart_reservation = await self.create_cart(data, restaurant_id)
                await self.mark_event_processed(data.event_id)
                return cart_reservation
            cart_items = cart_reservation.products.get("items", [])
            reserved_products = cart_reservation.products.get("products", [])
            if data.action == CartAction.ADD:
                demands = await self.get_product_demands(
                    data.dish_id,
                    data.quantity,
                    restaurant_id)
                await self.change_product_quantity(restaurant_id, demands)
                item = next((i for i in cart_items if i["dish_id"] == data.dish_id), None)
                if item:
                    item["quantity"] += data.quantity
                else:
                    cart_items.append({
                        "dish_id": data.dish_id,
                        "quantity": data.quantity
                    })
                for product_id, quantity in demands.items():
                    reserved_product = next((p for p in reserved_products if p["product_id"] == product_id), None)
                    if reserved_product:
                        reserved_product["quantity"] = str(Decimal(reserved_product["quantity"]) + quantity)
                    else:
                        reserved_products.append({
                            "product_id": product_id,
                            "quantity": str(quantity),
                        })
            elif data.action == CartAction.REMOVE:
                item = next((i for i in cart_items if i["dish_id"] == data.dish_id), None)
                if item is None:
                    await self.mark_event_processed(data.event_id)
                    return cart_reservation
                if item["quantity"] < data.quantity:
                    raise HTTPException(409, f"Cannot remove {data.quantity}: only {item['quantity']} in cart")
                demands = await self.get_product_demands(
                    data.dish_id,
                    data.quantity,
                    restaurant_id)
                await self.change_product_quantity(restaurant_id, demands, release=True)
                item["quantity"] -= data.quantity
                if item["quantity"] == 0:
                    cart_items.remove(item)
                for product_id, quantity in demands.items():
                    reserved_product = next((p for p in reserved_products if p["product_id"] == product_id), None)
                    if reserved_product:
                        remaining = Decimal(reserved_product["quantity"]) - quantity
                        if remaining <= 0:
                            reserved_products.remove(reserved_product)
                        else:
                            reserved_product["quantity"] = str(remaining)
            elif data.action == CartAction.CLEAR:
                if not reserved_products and not cart_items:
                    await self.mark_event_processed(data.event_id)
                    return cart_reservation
                demands = {
                    int(p["product_id"]): Decimal(p["quantity"]) for p in reserved_products}
                await self.change_product_quantity(restaurant_id, demands, release=True)
                cart_items.clear()
                reserved_products.clear()
            cart_reservation.products = {"items": cart_items, "products": reserved_products}
            cart_reservation.expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)
            await self.db.flush()
            await self.db.refresh(cart_reservation)
            await self.mark_event_processed(data.event_id)
            return cart_reservation

    async def get_product_demands(self, dish_id: int, dish_quantity: int, restaurant_id: UUID) -> dict[int, Decimal]:
        result = await self.db.execute(
            select(Recipe)
            .options(selectinload(Recipe.recipe_datas))
            .where(Recipe.menu_id == dish_id, Recipe.restaurant_id == restaurant_id))
        recipe = result.scalar_one_or_none()
        if recipe is None:
            raise HTTPException(404, "Recipe not found")
        demands: dict[int, Decimal] = {}
        for recipe_data in recipe.recipe_datas:
            product_id = recipe_data.product_id
            quantity = Decimal(str(recipe_data.quantity)) * dish_quantity
            demands[product_id] = demands.get(product_id, Decimal("0")) + quantity
        return demands

    async def change_product_quantity(self, restaurant_id: UUID, demands: dict[int, Decimal], release: bool = False) -> None:
        if not demands:
            return
        result = await self.db.execute(
            select(Product)
            .where(
                Product.id.in_(sorted(demands.keys())),
                Product.restaurant_id == restaurant_id).order_by(Product.id).with_for_update())
        products = {product.id: product for product in result.scalars().all()}
        if len(products) != len(demands):
            raise HTTPException(404, "Product not found")
        if not release:
            for product_id, quantity in demands.items():
                if products[product_id].quantity < quantity:
                    raise HTTPException(409, f"Insufficient quantity for product: {products[product_id].name}")
        for product_id, quantity in demands.items():
            if release:
                products[product_id].quantity += quantity
            else:
                products[product_id].quantity -= quantity

    async def checkout_cart(self, data: CartCheckoutRequest, restaurant_id: UUID, slug : str, is_guest : bool) -> dict:
        async with self.db.begin():
            if await self.is_event_processed(data.event_id):
                return {"success": True, "idempotent": True}
            result = await self.db.execute(
                select(CartReservation)
                .where(
                    CartReservation.client_id == data.client_id,
                    CartReservation.status == ReservationStatus.PENDING,
                    CartReservation.restaurant_id == restaurant_id).with_for_update())
            cart = result.scalar_one_or_none()
            if cart is None:
                raise HTTPException(404, "Cart not found")
            if cart.expires_at <= datetime.now(timezone.utc):
                demands = {int(p["product_id"]): Decimal(p["quantity"]) for p in cart.products.get("products", [])}
                if demands:
                    await self.change_product_quantity(restaurant_id, demands, release=True)
                cart.status = ReservationStatus.EXPIRED
                await self.db.flush()
                raise HTTPException(410, "Cart reservation expired")
            cart_items = cart.products.get("items", [])
            if not cart_items:
                raise HTTPException(409, "Cart is empty")
            items = await self.build_order_items(cart_items, restaurant_id)
            if is_guest:
                await send_order_items_to_order_service(ListOrderGuestDTO(order_items=items, client_id=data.client_id), slug)
            else:
                await send_order_items_to_order_service(ListOrderDTO(order_items=items), slug)
            cart.status = ReservationStatus.CONFIRMED
            await self.db.flush()
            await self.mark_event_processed(data.event_id)
            return {"success": True, "items": items}

    async def build_order_items(self, cart_items: list[dict], restaurant_id: UUID) -> list[OrderItemDTO]:
        dish_ids = sorted({int(i["dish_id"]) for i in cart_items})
        if not dish_ids:
            raise HTTPException(409, "Cart is empty")
        result = await self.db.execute(
            select(Menu)
            .options(
                selectinload(Menu.recipe)
                .selectinload(Recipe.recipe_datas)
                .selectinload(RecipeData.product)
            ).where(Menu.id.in_(dish_ids), Menu.restaurant_id == restaurant_id))
        dishes = {d.id: d for d in result.scalars().all()}
        if len(dishes) != len(dish_ids):
            raise HTTPException(409, "Some dishes are no longer available")
        items: list[OrderItemDTO] = []
        for i in cart_items:
            dish = dishes[int(i["dish_id"])]
            if dish.dish_status != DishStatus.AVAILABLE:
                raise HTTPException(409, f"Dish '{dish.dish_name}' is unavailable")
            recipe_data = []
            if dish.recipe:
                recipe_data = [
                    RecipeProductDto(
                        product_id=rd.product_id,
                        quantity=rd.quantity,
                        unit=rd.product.unit) for rd in dish.recipe.recipe_datas]
            items.append(OrderItemDTO(
                dish_id=dish.id,
                dish_name=dish.dish_name,
                price=dish.price,
                quantity=int(i["quantity"]),
                is_drink=dish.is_drink,
                recipe_data=recipe_data
            ))
        return items
