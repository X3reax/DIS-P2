"""SQLAlchemy ORM models for the Global Entry Layer PostgreSQL database."""

import enum
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SQLEnum,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class GlobalBase(DeclarativeBase):
    pass


class UserRole(str, enum.Enum):
    MARKET_PARTICIPANT = "MARKET_PARTICIPANT"
    ADMINISTRATOR = "ADMINISTRATOR"


class RegionId(str, enum.Enum):
    SOUTH_WEST_FINLAND = "SOUTH_WEST_FINLAND"
    NORTH_FINLAND = "NORTH_FINLAND"
    SOUTH_EAST_FINLAND = "SOUTH_EAST_FINLAND"


class User(GlobalBase):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    legal_full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(SQLEnum(UserRole, name="user_role_enum"), nullable=False)
    region_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    administrator: Mapped[Optional["Administrator"]] = relationship(
        "Administrator",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )


class Administrator(GlobalBase):
    __tablename__ = "administrators"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    admin_level: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint("admin_level >= 1 AND admin_level <= 5", name="chk_admin_level_range"),
    )

    user: Mapped["User"] = relationship("User", back_populates="administrator")
    actions_performed: Mapped[List["ActionPerformed"]] = relationship(
        "ActionPerformed",
        back_populates="administrator",
    )


class AdministratorAction(GlobalBase):
    __tablename__ = "administrator_actions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    action: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    minimum_required_level: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "minimum_required_level >= 1 AND minimum_required_level <= 5",
            name="chk_min_required_level_range",
        ),
    )

    performed_logs: Mapped[List["ActionPerformed"]] = relationship(
        "ActionPerformed",
        back_populates="action_def",
    )


class ActionPerformed(GlobalBase):
    __tablename__ = "action_performed"

    admin_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("administrators.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    action_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("administrator_actions.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        primary_key=True,
        default=utc_now,
    )
    target_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    target_region_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    administrator: Mapped["Administrator"] = relationship("Administrator", back_populates="actions_performed")
    action_def: Mapped["AdministratorAction"] = relationship("AdministratorAction", back_populates="performed_logs")
