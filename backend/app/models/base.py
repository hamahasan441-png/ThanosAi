from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Declarative base for future models.

    Phase 01 does not map business entities. Alembic owns ``schema_meta``,
    which is an operational marker rather than a domain table.
    """
