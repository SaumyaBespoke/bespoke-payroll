from sqlalchemy import Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID

from database import Base


class PayrollSchedule(Base):
    __tablename__ = "payroll_schedule"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_payroll_schedule_singleton"),
        CheckConstraint("day_of_month BETWEEN 1 AND 31", name="ck_payroll_schedule_day"),
    )

    id = Column(Integer, primary_key=True)
    enabled = Column(Boolean, nullable=False)
    day_of_month = Column(Integer, nullable=False)
    next_date = Column(Date, nullable=True)
    updated_by = Column(UUID(as_uuid=True), ForeignKey("nc_user.user_id"), nullable=True)
    last_period = Column(String(7))
    last_result = Column(JSONB)


class PayrollMonthlyInput(Base):
    __tablename__ = "payroll_monthly_input"

    employee_id = Column(UUID(as_uuid=True), ForeignKey("nc_employee_details.user_id"), primary_key=True)
    pay_period = Column(String(7), primary_key=True)
    items = Column(JSONB, nullable=False)
    updated_by = Column(UUID(as_uuid=True), ForeignKey("nc_user.user_id"), nullable=False)


class PayrollEmployeeSync(Base):
    __tablename__ = "payroll_employee_sync"
    __table_args__ = (CheckConstraint("id = 1", name="ck_payroll_employee_sync_singleton"),)

    id = Column(Integer, primary_key=True)
    last_attempt_at = Column(DateTime(timezone=True), nullable=True)
    last_successful_at = Column(DateTime(timezone=True), nullable=True)
    last_result = Column(JSONB, nullable=True)
