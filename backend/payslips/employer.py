import os


def employer_details() -> dict:
    return {
        "name": os.getenv("PAYROLL_EMPLOYER_NAME", "Bespoke Technology Pvt Ltd"),
        "address_lines": [
            line.strip()
            for line in os.getenv("PAYROLL_EMPLOYER_ADDRESS", "Bengaluru, Karnataka|India").split("|")
            if line.strip()
        ],
    }
