"""Pydantic request/response models for auth."""

import re
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator

# Basic shape check only (spec 9.1): one @, no whitespace, a dot in the domain.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
# Passwords are not stripped: every character counts. 128 max caps hashing cost.
Password = Annotated[str, Field(min_length=8, max_length=128)]


def normalize_email(value: str) -> str:
    """Trim + lowercase, then validate length and basic format."""
    email = value.strip().lower()
    if len(email) > 254 or not _EMAIL_RE.match(email):
        raise ValueError("Enter a valid email address.")
    return email


class RegisterIn(BaseModel):
    name: Name
    email: str
    password: Password

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return normalize_email(v)


class MessageOut(BaseModel):
    message: str
