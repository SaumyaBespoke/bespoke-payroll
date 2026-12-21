from uuid import UUID as UUIDValue

from sqlalchemy import Boolean, CheckConstraint, String, Text, UniqueConstraint, false
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class nc_EmployeeDetails(Base):
    __tablename__ = "nc_employee_details"
    __table_args__ = (
        CheckConstraint("job_code = user_id", name="ck_employee_job_matches_profile_id"),
        UniqueConstraint("employee_code", name="uq_employee_code"),
    )

    job_code: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True), unique=True)
    employee_code: Mapped[str] = mapped_column(String(50))
    work_email: Mapped[str | None] = mapped_column(String(254))
    first_name: Mapped[str] = mapped_column(String(100))
    middle_name: Mapped[str | None] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    designation: Mapped[str | None] = mapped_column(String(255))
    department: Mapped[str | None] = mapped_column(String(100))
    bank_name: Mapped[str | None] = mapped_column(String(100))
    account_last_four: Mapped[str | None] = mapped_column(String(4))
    work_location: Mapped[str | None] = mapped_column(String(100))
    pan_last_four: Mapped[str | None] = mapped_column(String(4))
    uan_last_four: Mapped[str | None] = mapped_column(String(4))
    account_number_encrypted: Mapped[str | None] = mapped_column(Text)
    pan_number_encrypted: Mapped[str | None] = mapped_column(Text)
    uan_number_encrypted: Mapped[str | None] = mapped_column(Text)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())

    @property
    def full_name(self) -> str:
        return " ".join(filter(None, (self.first_name, self.middle_name, self.last_name)))
