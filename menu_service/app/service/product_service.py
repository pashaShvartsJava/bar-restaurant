from uuid import UUID

from ..model.product import Product
from ..repository.product_repository import ProductRepository
from typing import List

from ..schema.cart_schema import CartUpdateRequest, CartCheckoutRequest


class ProductService:

    def __init__(self, product_repository : ProductRepository):
        self.product_repository = product_repository

    async def get_all_products(self) -> List[Product]:
        return await self.product_repository.get_all_products()

    async def update_cart(self, data : CartUpdateRequest, restaurant_id : UUID):
        return await self.product_repository.update_cart(data, restaurant_id)

    async def checkout_cart(self, data: CartCheckoutRequest, restaurant_id: UUID, slug : str, is_guest : bool) -> dict:
        return await self.product_repository.checkout_cart(data, restaurant_id, slug, is_guest)