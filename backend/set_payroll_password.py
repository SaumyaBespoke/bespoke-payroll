"""Set or reset a local password for an existing Payroll staff account."""

import argparse
from getpass import getpass

from sqlalchemy import func, select

from database import SessionLocal
from models.user import nc_user
from security import STAFF_ROLES
from services.password_auth import hash_password
from services.password_policy import require_acceptable_password


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    args = parser.parse_args()
    email = args.email.strip().lower()
    with SessionLocal.begin() as db:
        user = db.scalar(select(nc_user).where(
            func.lower(nc_user.emailID) == email,
            nc_user.accessLevel.in_(STAFF_ROLES), nc_user.deleted.is_(False), nc_user.status == 1,
        ).with_for_update())
        if user is None:
            parser.error("Active Payroll staff account was not found.")
        password = getpass("New Payroll password: ")
        confirmation = getpass("Confirm password: ")
        if password != confirmation:
            parser.error("Passwords do not match.")
        try:
            require_acceptable_password(password, email=user.emailID, names=(user.firstName, user.lastName))
            user.password_hash = hash_password(password)
            user.token_version += 1
        except ValueError as exc:
            parser.error(str(exc))
    print("Payroll password configured.")


if __name__ == "__main__":
    main()
