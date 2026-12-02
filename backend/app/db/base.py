"""Declarative base shared by every ORM model.

A single ``Base`` is what makes Alembic aware of the whole schema: its metadata
holds every table imported anywhere in the application.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all ORM models."""
