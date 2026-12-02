"""ORM models.

Importing the package registers every model on ``Base.metadata``, which is what
Alembic autogenerate and the test fixtures rely on.
"""

from app.models.session import TestingSession

__all__ = ["TestingSession"]
