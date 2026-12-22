from datetime import datetime
from uuid import UUID as UUIDValue

from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, Integer, String, false, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class nc_user(Base):
    __tablename__ = "nc_user"
    __table_args__ = (CheckConstraint('"accessLevel" IN (3, 4)', name="ck_payroll_finance_role"),)

    user_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True), primary_key=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    emailID: Mapped[str] = mapped_column(String(254), nullable=False)
    firstName: Mapped[str] = mapped_column(String(100), nullable=False)
    lastName: Mapped[str] = mapped_column(String(100), nullable=False)
    accessLevel: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())


Index("uq_payroll_staff_email", func.lower(nc_user.emailID), unique=True,
      postgresql_where=nc_user.accessLevel.in_((3, 4)))


class PayrollLoginThrottle(Base):
    __tablename__ = "payroll_login_throttle"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
