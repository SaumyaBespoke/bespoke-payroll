"""Export the published payslip metadata using the Nucleus import contract."""

import csv
from io import BytesIO, StringIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from models.payroll.nucleus_sync import PayslipNucleusSync
from models.payroll.payslips import nc_payslip
from services.payroll.payslip_versions import latest_payslip_version_filter
from services.payroll.nucleus_sync import publication_predecessor
from fastapi import HTTPException


HEADERS = (
    "employee_code", "pay_period", "payslip_name", "storage_provider",
    "drive_file_id", "s3_object_key", "version", "supersedes_payslip_code",
)


def payroll_report_rows(db, run_code):
    records = (
        db.query(nc_payslip, PayslipNucleusSync)
        .outerjoin(PayslipNucleusSync, PayslipNucleusSync.payslip_code == nc_payslip.payslip_code)
        .filter(nc_payslip.payroll_run_code == run_code,
                nc_payslip.lifecycle_status == "published",
                latest_payslip_version_filter(published_only=True))
        .order_by(nc_payslip.job_code).all()
    )
    rows = []
    for slip, delivery in records:
        if delivery is None:
            raise HTTPException(409, "A published payslip has no Nucleus metadata record")
        metadata = dict(delivery.payload)
        earlier = publication_predecessor(db, slip.supersedes_payslip_code)
        if earlier is not None:
            if earlier.status != "sent" or not earlier.nucleus_payslip_code:
                raise HTTPException(409, "The previous payslip version must be delivered before exporting its replacement metadata")
            metadata["supersedes_payslip_code"] = str(earlier.nucleus_payslip_code)
        rows.append(tuple(metadata.get(field) for field in HEADERS))
    return rows


def _csv_safe(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        raise HTTPException(422, "A metadata value is unsafe for CSV spreadsheet use. Export Excel instead.")
    return value


def csv_report(rows):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(HEADERS)
    writer.writerows(tuple(_csv_safe(value) for value in row) for row in rows)
    return output.getvalue().encode("utf-8-sig")


def excel_report(rows):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Payslip metadata"
    sheet.append(HEADERS)
    for row in rows:
        sheet.append(row)
        for cell, value in zip(sheet[sheet.max_row], row):
            if isinstance(value, str):
                cell.data_type = "s"
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor="152337")
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 24
    sheet.freeze_panes = "C2"
    sheet.auto_filter.ref = sheet.dimensions
    for index, width in enumerate((18, 16, 32, 22, 44, 70, 12, 42), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()
