"""Provision a Finance operator from the backend command line."""

import argparse
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from database import SessionLocal
from models.user import nc_user
from security import PAYROLL_ADMIN_ACCESS_LEVEL, STAFF_ROLES


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("first_name")
    parser.add_argument("last_name")
    args = parser.parse_args()
    email = args.email.strip().lower()
    if "@" not in email or len(email) > 254:
        parser.error("Enter a valid operator email address.")
    try:
        with SessionLocal.begin() as db:
            existing = db.scalar(select(nc_user).where(func.lower(nc_user.emailID) == email,
                                                       nc_user.accessLevel.in_(STAFF_ROLES)))
            if existing:
                parser.error("A payroll operator already uses this email.")
            db.add(nc_user(user_id=uuid4(), emailID=email, firstName=args.first_name,
                           lastName=args.last_name, accessLevel=PAYROLL_ADMIN_ACCESS_LEVEL))
    except IntegrityError:
        parser.error("A payroll operator already uses this email.")
    print("Payroll operator created.")


if __name__ == "__main__":
    main()
