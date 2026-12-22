from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UUIDPk


class User(UUIDPk, Timestamps, Base):
    __tablename__ = "users"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(128), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    notification_prefs: Mapped[dict] = mapped_column(
        JSON, default=lambda: {"email_updates": True, "follow_up_reminders": True}
    )

    complaints = relationship(
        "Complaint", back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def email_verified(self) -> bool:
        return self.email_verified_at is not None

    @property
    def is_admin(self) -> bool:
        """Listed in ADMIN_EMAILS. In production the address must also be verified: anyone can register any address, so
        an unverified match proves nothing."""
        from app.core.config import get_settings

        s = get_settings()
        return self.email.lower() in s.admin_email_set and (self.email_verified or not s.is_production)
