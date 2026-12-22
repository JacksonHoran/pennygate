"""Declarative base shared by every SQLAlchemy model."""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Fixed constraint names let migrations drop or alter a constraint by name.
# Without them PostgreSQL picks the names, and Alembic cannot refer to them.
_NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Base class for all models. Alembic migrates from its metadata."""

    metadata = MetaData(naming_convention=_NAMING_CONVENTION)
