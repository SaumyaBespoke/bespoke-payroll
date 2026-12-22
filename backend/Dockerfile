FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
WORKDIR /app/backend

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && python -m playwright install --with-deps chromium

COPY alembic ./alembic
COPY endpoints ./endpoints
COPY models ./models
COPY payslips ./payslips
COPY schemas ./schemas
COPY services ./services
COPY *.py alembic.ini ./

RUN groupadd --gid 10001 payroll && useradd --uid 10001 --gid payroll --create-home payroll \
    && mkdir -p /data/payroll && chown payroll:payroll /data/payroll
USER payroll
ENV PAYSLIP_STORAGE_ROOT=/data/payroll
EXPOSE 8001
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
