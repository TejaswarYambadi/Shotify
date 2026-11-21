"""Pydantic request/response models for auth."""

import re
import unicodedata
from datetime import datetime
from uuid import UUID
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator

# Basic shape check only (spec 9.1): one @, no whitespace, a dot in the domain.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# C0 + DEL + C1 control characters. NUL in particular is rejected by Postgres TEXT,
# which would otherwise surface as a 500 after the (expensive) password hash.
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
# Passwords are not stripped: every character counts. 128 max caps hashing cost.
# They are only hashed, never stored as text, so control characters are allowed.
Password = Annotated[str, Field(min_length=8, max_length=128)]


def _reject_control_chars(value: str) -> str:
    if _CONTROL_RE.search(value):
        raise ValueError("Must not contain control characters.")
    return value


def _reject_format_chars(value: str) -> str:
    """Emails: reject every Unicode category Cf character (zero-width, bidi overrides
    like U+202E, word joiner, BOM): invisible characters that let one address
    impersonate another. Registration only, so existing accounts can still log in."""
    if any(unicodedata.category(c) == "Cf" for c in value):
        raise ValueError("Must not contain invisible formatting characters.")
    return value


# Names: only the Cf characters that reorder or pad text invisibly. ZWJ (U+200D,
# emoji sequences), ZWNJ (U+200C, Persian/Indic spelling) and soft hyphen (U+00AD)
# are legitimate in names and stay allowed.
_NAME_DENIED_CHARS = frozenset(
    "‎‏"  # LRM, RLM
    "‪‫‬‭‮"  # bidi embeddings / overrides, PDF
    "⁦⁧⁨⁩"  # bidi isolates, PDI
    "​⁠﻿"  # zero-width space, word joiner, BOM / ZWNBSP
)


def _reject_name_bidi_and_padding(value: str) -> str:
    if any(c in _NAME_DENIED_CHARS for c in value):
        raise ValueError("Must not contain bidirectional control or invisible spacing characters.")
    return value


def normalize_email(value: str) -> str:
    """Trim + lowercase, then validate length, control chars and basic format."""
    email = _reject_control_chars(value.strip().lower())
    if len(email) > 254 or not _EMAIL_RE.match(email):
        raise ValueError("Enter a valid email address.")
    return email


class RegisterIn(BaseModel):
    name: Name
    email: str
    password: Password

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _reject_name_bidi_and_padding(_reject_control_chars(v))

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return _reject_format_chars(normalize_email(v))


class ChangePasswordIn(BaseModel):
    # Current password: no 8-char minimum (a short one is simply "incorrect").
    current_password: Annotated[str, Field(min_length=1, max_length=128)]
    new_password: Password


class DeletionRequestIn(BaseModel):
    password: Annotated[str, Field(min_length=1, max_length=128)]


class MessageOut(BaseModel):
    message: str


class LoginIn(BaseModel):
    email: str
    # No 8-char minimum: a short password is simply a wrong one (generic 401).
    # 128 max caps Argon2 input, as at registration.
    password: Annotated[str, Field(min_length=1, max_length=128)]

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return normalize_email(v)


class MeOut(BaseModel):
    id: UUID
    name: str
    email: str
    status: str
    deletion_scheduled_for: datetime | None
