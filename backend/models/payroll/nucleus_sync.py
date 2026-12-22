"""Durable publication queue and Nucleus receipt for each payslip version."""

from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, ForeignKey, Integer, JSON, String, Text, false, func
from sqlalchemy.dialects.postgresql import UUID

from database import Base


class PayslipNucleusSync(Base):
    __tablename__ = "payroll_nucleus_sync"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'sent', 'failed')", name="ck_payroll_nucleus_sync_status"),
    )

    payslip_code = Column(UUID(as_uuid=True), ForeignKey("nc_payslip.payslip_code"), primary_key=True)
    payload = Column(JSON, nullable=False)
    status = Column(String(10), nullable=False, server_default="pending")
    attempts = Column(Integer, nullable=False, server_default="0")
    next_attempt_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), index=True)
    nucleus_payslip_code = Column(UUID(as_uuid=True), nullable=True)
    last_error = Column(Text, nullable=True)
    last_attempt_at = Column(DateTime(timezone=True), nullable=True)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    delivery_generation = Column(Integer, nullable=False, server_default="0")
    retry_requires_new_key = Column(Boolean, nullable=False, server_default=false())
