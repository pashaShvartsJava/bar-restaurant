from uuid import UUID
from ..repository.product_repository import ProductRepository
from ..repository.reserved_products_repository import ReservedProductsRepository
from ..schema.order_item_schema import ListOrderDTO, ListOrderGuestDTO


class ReservedProductsService:

    def __init__ (self, reserved_products_repository : ReservedProductsRepository, product_repository : ProductRepository):
        self.reserved_products_repository = reserved_products_repository
        self.product_repository = product_repository