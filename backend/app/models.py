"""ORM models. Empty in Phase 0; users and bookings arrive in Phases 1 and 2.

Alembic imports this module so that every model is registered on Base.metadata.
"""

from app.db import Base

__all__ = ["Base"]
