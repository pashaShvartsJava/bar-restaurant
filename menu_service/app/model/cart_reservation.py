from sqlalchemy.dialects.postgresql import UUID, JSONB

from sqlalchemy import Column, Integer, String, DECIMAL, Enum as SQLEnum, ForeignKey, Boolean, DateTime, func
from sqlalchemy.orm import relationship

from ..database.database import Base
from enum import Enum


class ReservationStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class CartReservation(Base):
    __tablename__ = "cart_reservations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    client_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    products = Column(JSONB, nullable=False, default=list)
    status = Column(SQLEnum(ReservationStatus), nullable=False, default=ReservationStatus.PENDING)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(),onupdate=func.now())
    restaurant_id = Column(UUID(as_uuid=True), nullable=False, index=True)