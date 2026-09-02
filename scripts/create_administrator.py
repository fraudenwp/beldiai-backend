"""Create the first administrator.

Every administrator endpoint requires an administrator token, so the very
first one cannot be created through the API -- something has to break that
circle from outside it. This script is that something.

Usage (inside the web container):

    python -m scripts.create_administrator \\
        --email admin@belediye.gov.tr --first-name Ada --last-name Yilmaz

The password is read from the ADMIN_PASSWORD environment variable, or prompted
for, rather than taken as an argument: arguments end up in shell history and in
`ps` output for every user on the machine.

Re-running with an existing e-mail resets that administrator's password
instead of failing, which is also the way out of a lost-password lockout.
"""

import argparse
import asyncio
import getpass
import os
import sys

from sqlalchemy.sql import select, update

from src.database import SessionLocal
from src.models.categories.sqlmodels.administrator import Administrator
from src.utils.password import hash_password

_MIN_PASSWORD_LENGTH = 8


async def create_administrator(
    email: str, first_name: str, last_name: str, password: str
) -> str:
    async with SessionLocal() as db:
        existing = (
            (
                await db.execute(
                    select(Administrator).where(Administrator.email == email)
                )
            )
            .scalars()
            .one_or_none()
        )

        if existing is not None:
            await db.execute(
                update(Administrator)
                .where(Administrator.id == existing.id)
                .values(password_hash=hash_password(password), deleted_at=None)
            )
            await db.commit()
            return f"password reset for existing administrator {email} ({existing.id})"

        administrator = Administrator(
            email=email,
            first_name=first_name,
            last_name=last_name,
            password_hash=hash_password(password),
        )
        db.add(administrator)
        await db.commit()
        return f"administrator created: {email} ({administrator.id})"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--first-name", required=True)
    parser.add_argument("--last-name", required=True)
    args = parser.parse_args()

    password = os.getenv("ADMIN_PASSWORD") or getpass.getpass("Password: ")
    if len(password) < _MIN_PASSWORD_LENGTH:
        print(
            f"Password must be at least {_MIN_PASSWORD_LENGTH} characters.",
            file=sys.stderr,
        )
        return 1

    print(
        asyncio.run(
            create_administrator(args.email, args.first_name, args.last_name, password)
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
