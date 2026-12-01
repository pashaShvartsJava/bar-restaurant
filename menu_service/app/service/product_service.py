from ..model.product import Product
from ..repository.product_repository import ProductRepository
from typing import List

from ..schema.cart_schema import CartUpdateRequest


class ProductService:

    def __init__(self, product_repository : ProductRepository):
        self.product_repository = product_repository

    async def get_all_products(self) -> List[Product]:
        return await self.product_repository.get_all_products()

    async def update_cart(self, data : CartUpdateRequest):
        return await self.product_repository.update_cart(data)