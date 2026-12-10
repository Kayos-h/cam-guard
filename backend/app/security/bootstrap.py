"""Create the first organization/owner from environment settings."""

from __future__ import annotations

import logging

from app.config import settings
from app.database import SessionLocal
from app.models.entities import Organization, Portfolio, User
from app.security.passwords import hash_password


logger = logging.getLogger(__name__)


def bootstrap_admin() -> None:
    """Ensure a first owner exists when bootstrap credentials are configured.

    This also assigns legacy portfolios without an organization to the sole
    organization, preventing an upgrade from silently orphaning existing data.
    """
    if not settings.auth_enabled:
        return
    if settings.auth_secret == "dev-insecure-secret-change-me-please-rotate":
        logger.warning(
            "AUTH_SECRET is using the insecure development default. Set AUTH_SECRET in production."
        )

    db = SessionLocal()
    try:
        if not settings.bootstrap_admin_email or not settings.bootstrap_admin_password:
            return

        user_count = db.query(User).count()
        if user_count == 0:
            organization = Organization(name="Default Organization")
            db.add(organization)
            db.flush()
            owner = User(
                organization_id=organization.id,
                email=settings.bootstrap_admin_email.strip().lower(),
                password_hash=hash_password(settings.bootstrap_admin_password),
                role="owner",
                is_active=True,
                email_verified=True,
            )
            db.add(owner)
            db.commit()
            logger.info("Created bootstrap owner %s", owner.email)
            return

        organizations = db.query(Organization).all()
        if len(organizations) == 1:
            updated = (
                db.query(Portfolio)
                .filter(Portfolio.organization_id.is_(None))
                .update({Portfolio.organization_id: organizations[0].id})
            )
            if updated:
                db.commit()
                logger.info("Assigned %s legacy portfolio(s) to %s", updated, organizations[0].name)
    except Exception:
        db.rollback()
        logger.exception("Could not bootstrap the initial admin user")
    finally:
        db.close()
