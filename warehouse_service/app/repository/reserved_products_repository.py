import uuid
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select, or_, and_, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..models.outbox_events_model import OutboxEvent
from ..models.products_model import Product, Unit
from ..models.reserved_products_model import ReservedProduct
from ..models.supplies_model import Supply
from ..schema.order_item_schema import ListOrderDTO, ListOrderGuestDTO


class ReservedProductsRepository:

    def __init__(self, db : AsyncSession):
        self.db = db

    async def update(self, reserved_product : ReservedProduct):
        await self.db.flush()
        await self.db.refresh(reserved_product)