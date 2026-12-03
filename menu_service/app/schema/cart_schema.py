from enum import Enum
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class CartAction(str, Enum):
    ADD = "add"
    REMOVE = "remove"
    CLEAR = "clear"

class CartItem(BaseModel):
    dish_id: int
    quantity: int

class CartUpdateRequest(BaseModel):
    client_id: UUID
    event_id: UUID
    action: CartAction
    dish_id: int | None = None
    quantity: int | None = None
    cart_items: list[CartItem] | None = None

    @model_validator(mode="after")
    def validate_action(self):
        if self.action in (CartAction.ADD, CartAction.REMOVE):
            if self.dish_id is None:
                raise ValueError("dish_id is required")
            if self.quantity is None:
                raise ValueError("quantity is required")
        if self.action == CartAction.CLEAR:
            if self.dish_id is not None or self.quantity is not None:
                raise ValueError("dish_id and quantity must be omitted for clear")
        return self

class CartCheckoutRequest(BaseModel):
    client_id: UUID
    event_id: UUID




