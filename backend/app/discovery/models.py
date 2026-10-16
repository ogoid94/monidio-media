"""SQLAlchemy model for recommendation dismissals (DATA_MODEL §6)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Index, PrimaryKeyConstraint, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class RecDismissal(Base):
    """Permanent user dismissal ('Not interested') for a media_id."""

    __tablename__ = "rec_dismissals"
    __table_args__ = (
        PrimaryKeyConstraint("user_id", "media_id", name="pk_rec_dismissals"),
        Index(
            "ix_rec_dismissals_user_dismissed_at",
            "user_id",
            text("dismissed_at DESC"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("media.id", ondelete="CASCADE"),
        nullable=False,
    )
    dismissed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
