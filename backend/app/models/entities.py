"""SQLAlchemy ORM entities for CAM Guard portfolios, leases, statements, and audits."""

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Organization(Base):
    """Tenant boundary for all portfolios, users, and audit-log entries."""

    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    users: Mapped[list["User"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )
    portfolios: Mapped[list["Portfolio"]] = relationship(back_populates="organization")


class User(Base):
    """Authenticated operator belonging to one organization."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(500), nullable=False)
    role: Mapped[str] = mapped_column(String(24), default="analyst", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    verification_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verification_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reset_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reset_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    organization: Mapped["Organization"] = relationship(back_populates="users")


class AuditLog(Base):
    """Immutable record of security- and audit-relevant user actions."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True
    )
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Portfolio(Base):
    """Top-level multi-unit operator or CPA client portfolio."""

    __tablename__ = "portfolios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    owner_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    organization: Mapped["Organization | None"] = relationship(back_populates="portfolios")
    stores: Mapped[list["Store"]] = relationship(
        back_populates="portfolio", cascade="all, delete-orphan"
    )


class Store(Base):
    """Individual leased commercial location inside a portfolio."""

    __tablename__ = "stores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    store_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    landlord_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    suite_sqft: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    total_center_sqft: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    portfolio: Mapped["Portfolio"] = relationship(back_populates="stores")
    documents: Mapped[list["Document"]] = relationship(back_populates="store", cascade="all, delete-orphan")
    rulebooks: Mapped[list["LeaseRulebook"]] = relationship(back_populates="store", cascade="all, delete-orphan")
    cam_statements: Mapped[list["CamStatement"]] = relationship(back_populates="store", cascade="all, delete-orphan")
    disputes: Mapped[list["Dispute"]] = relationship(back_populates="store", cascade="all, delete-orphan")


class Document(Base):
    """Uploaded PDF or spreadsheet file (base lease, amendment, or CAM statement)."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(40), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    billing_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    parsed_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    store: Mapped["Store"] = relationship(back_populates="documents")
    cam_statements: Mapped[list["CamStatement"]] = relationship(back_populates="document")


class LeaseRulebook(Base):
    """Structured lease compliance ruleset extracted from base lease + amendments."""

    __tablename__ = "lease_rulebooks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verification_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    extraction_mode: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    llm_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    citation_checks_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    extraction_warnings_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    rules_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_document_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    store: Mapped["Store"] = relationship(back_populates="rulebooks")


class CamStatement(Base):
    """Annual or periodic landlord CAM/NNN reconciliation statement."""

    __tablename__ = "cam_statements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), nullable=False)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    billing_year: Mapped[int] = mapped_column(Integer, nullable=False)
    statement_received_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    audit_deadline_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    total_pool_billed: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    tenant_billed_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    printed_tenant_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    prior_year_controllable_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    controllable_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    cap_limit_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    weighted_pro_rata_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 5), nullable=True)
    ingestion_warnings_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    audit_warnings_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    audit_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    store: Mapped["Store"] = relationship(back_populates="cam_statements")
    document: Mapped["Document | None"] = relationship(back_populates="cam_statements")
    line_items: Mapped[list["CamLineItem"]] = relationship(back_populates="statement", cascade="all, delete-orphan")
    findings: Mapped[list["AuditFinding"]] = relationship(back_populates="statement", cascade="all, delete-orphan")
    disputes: Mapped[list["Dispute"]] = relationship(back_populates="statement", cascade="all, delete-orphan")

    @property
    def ingestion_warnings(self) -> list[str]:
        try:
            value = json.loads(self.ingestion_warnings_json or "[]")
        except json.JSONDecodeError:
            return []
        return value if isinstance(value, list) else []


class CamLineItem(Base):
    """Normalized expense line item parsed from a landlord CAM statement."""

    __tablename__ = "cam_line_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    statement_id: Mapped[int] = mapped_column(ForeignKey("cam_statements.id", ondelete="CASCADE"), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_description: Mapped[str] = mapped_column(String(500), nullable=False)
    category: Mapped[str] = mapped_column(String(40), default="unknown", nullable=False)
    total_building_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    billed_share_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 5), nullable=True)
    tenant_billed_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    statement: Mapped["CamStatement"] = relationship(back_populates="line_items")
    findings: Mapped[list["AuditFinding"]] = relationship(back_populates="line_item")


class AuditFinding(Base):
    """Deterministic audit finding (compliant, needs_review, or violation) with citations."""

    __tablename__ = "audit_findings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    statement_id: Mapped[int] = mapped_column(ForeignKey("cam_statements.id", ondelete="CASCADE"), nullable=False)
    line_item_id: Mapped[int | None] = mapped_column(ForeignKey("cam_line_items.id", ondelete="SET NULL"), nullable=True)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(24), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    expected_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    billed_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    overcharge_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    lease_citation_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_citation_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bill_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    statement: Mapped["CamStatement"] = relationship(back_populates="findings")
    line_item: Mapped["CamLineItem | None"] = relationship(back_populates="findings")


class Dispute(Base):
    """Generated dispute letter and recovery lifecycle tracker for a store statement."""

    __tablename__ = "disputes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), nullable=False)
    statement_id: Mapped[int] = mapped_column(ForeignKey("cam_statements.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="drafted", nullable=False)
    total_claimed_overcharge: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    recovered_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    letter_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    letter_file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    store: Mapped["Store"] = relationship(back_populates="disputes")
    statement: Mapped["CamStatement"] = relationship(back_populates="disputes")
    events: Mapped[list["DisputeEvent"]] = relationship(
        back_populates="dispute",
        cascade="all, delete-orphan",
        order_by="DisputeEvent.created_at",
    )


class DisputeEvent(Base):
    """Timeline entry for dispute status changes, recovery updates, and notes."""

    __tablename__ = "dispute_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dispute_id: Mapped[int] = mapped_column(
        ForeignKey("disputes.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(32), default="note", nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status_from: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status_to: Mapped[str | None] = mapped_column(String(32), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    dispute: Mapped["Dispute"] = relationship(back_populates="events")


class Job(Base):
    """Durable background job record for long-running extraction workflows."""

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int | None] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), nullable=True)
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="queued", nullable=False)
    progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    message: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    store: Mapped["Store | None"] = relationship()


class RateLimitCounter(Base):
    """Durable per-window counter so auth throttling survives serverless scaling."""

    __tablename__ = "rate_limit_counters"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
