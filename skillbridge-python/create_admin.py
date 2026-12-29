"""Create a new administrator from a trusted local terminal."""

import re
from getpass import getpass

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import engine, initialize, passwords
from models import User


def main():
    name = input("Administrator name > ").strip()
    try:
        email = TypeAdapter(EmailStr).validate_python(input("Email > ").strip().lower())
    except ValidationError:
        raise SystemExit("Enter a valid email address.")
    if not name or max(len(name), len(email)) > 255:
        raise SystemExit("Enter a name and email of up to 255 characters each.")
    password = getpass("Password > ")
    if not (
        12 <= len(password) <= 72 and re.search("[A-Za-z]", password) and re.search("[0-9]", password)
    ):
        raise SystemExit("Use 12–72 characters including letters and numbers.")
    if password != getpass("Repeat password > "):
        raise SystemExit("Passwords do not match.")
    initialize()
    with Session(engine) as db, db.begin():
        if db.scalar(select(User.id).where(User.email == email)):
            raise SystemExit("Email already registered.")
        db.add(User(role="admin", name=name, email=email, password=passwords.hash(password)))
    print("Administrator created.")


if __name__ == "__main__":
    main()
