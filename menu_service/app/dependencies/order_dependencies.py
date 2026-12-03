import httpx

from ..config.config import settings
from ..schema.order_schema import OrderItemDTO, ListOrderDTO, ListOrderGuestDTO

INTERNAL_TOKEN = settings.internal_token

client_connection: httpx.AsyncClient | None = None

async def get_client() -> httpx.AsyncClient:
    global client_connection
    if client_connection is None:
        client_connection = httpx.AsyncClient(
            timeout=httpx.Timeout(5.0, connect=2.0),
            headers={"internal_token": INTERNAL_TOKEN},
        )
    return client_connection

async def send_order_items_to_order_service(order_items : ListOrderDTO | ListOrderGuestDTO, slug : str):
    client = await get_client()
    if isinstance(order_items, ListOrderDTO):
        response = await client.post(url=f"http://order-service:8007/r/{slug}/orders/create",
                      json=order_items.model_dump(mode="json"))
        response.raise_for_status()
    elif isinstance(order_items, ListOrderGuestDTO):
        response = await client.post(url=f"http://order-service:8007/r/{slug}/orders/create/guest",
                                     json=order_items.model_dump(mode="json"))
        response.raise_for_status()