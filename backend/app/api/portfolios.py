"""Portfolio, store, dashboard aggregation, and demo seed endpoints."""

from datetime import date
from decimal import Decimal
from pathlib import Path
import shutil

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.entities import AuditFinding, CamStatement, Dispute, Portfolio, Store
from app.security.context import (
    AuthContext,
    get_auth_context,
    log_action,
    require_admin,
    require_writer,
    scoped_portfolio,
    scoped_store,
)
from app.services.audit_workflow import (
    RulebookGateError,
    get_latest_rulebook_entity,
    rerun_statement_audit,
    seed_demo_portfolio,
)


router = APIRouter(tags=["portfolios"])


class PortfolioCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    owner_email: str | None = None


class PortfolioRead(BaseModel):
    id: int
    organization_id: int | None
    name: str
    owner_email: str | None

    model_config = {"from_attributes": True}


class StoreCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    store_code: str | None = None
    landlord_name: str | None = None
    address: str | None = None
    suite_sqft: Decimal | None = None
    total_center_sqft: Decimal | None = None


class StoreRead(BaseModel):
    id: int
    portfolio_id: int
    name: str
    store_code: str | None
    landlord_name: str | None
    address: str | None
    suite_sqft: Decimal | None
    total_center_sqft: Decimal | None

    model_config = {"from_attributes": True}


class StoreUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    store_code: str | None = None
    landlord_name: str | None = None
    address: str | None = None
    suite_sqft: Decimal | None = Field(default=None, gt=0)
    total_center_sqft: Decimal | None = Field(default=None, gt=0)


@router.post("/portfolios", response_model=PortfolioRead, status_code=201)
def create_portfolio(
    payload: PortfolioCreate,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Portfolio:
    require_writer(ctx)
    p = Portfolio(
        organization_id=ctx.organization_id,
        name=payload.name,
        owner_email=payload.owner_email or ctx.email,
    )
    db.add(p)
    db.flush()
    log_action(db, ctx, "portfolio.create", "portfolio", p.id, {"name": p.name})
    db.commit()
    db.refresh(p)
    return p


@router.get("/portfolios", response_model=list[PortfolioRead])
def list_portfolios(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[Portfolio]:
    query = db.query(Portfolio)
    if ctx.organization_id is not None:
        query = query.filter(Portfolio.organization_id == ctx.organization_id)
    return query.order_by(Portfolio.id.asc()).all()


@router.get("/portfolios/{portfolio_id}", response_model=PortfolioRead)
def get_portfolio(
    portfolio_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Portfolio:
    return scoped_portfolio(db, portfolio_id, ctx)


@router.post("/portfolios/{portfolio_id}/stores", response_model=StoreRead, status_code=201)
def create_store(
    portfolio_id: int,
    payload: StoreCreate,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Store:
    require_writer(ctx)
    scoped_portfolio(db, portfolio_id, ctx)
    store = Store(
        portfolio_id=portfolio_id,
        name=payload.name,
        store_code=payload.store_code,
        landlord_name=payload.landlord_name,
        address=payload.address,
        suite_sqft=payload.suite_sqft,
        total_center_sqft=payload.total_center_sqft,
    )
    db.add(store)
    db.flush()
    log_action(db, ctx, "store.create", "store", store.id, {"name": store.name})
    db.commit()
    db.refresh(store)
    return store


@router.get("/portfolios/{portfolio_id}/stores", response_model=list[StoreRead])
def list_portfolio_stores(
    portfolio_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[Store]:
    scoped_portfolio(db, portfolio_id, ctx)
    return db.query(Store).filter(Store.portfolio_id == portfolio_id).order_by(Store.id.asc()).all()


@router.get("/stores/{store_id}", response_model=StoreRead)
def get_store(
    store_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Store:
    return scoped_store(db, store_id, ctx)


@router.patch("/stores/{store_id}", response_model=StoreRead)
def update_store(
    store_id: int,
    payload: StoreUpdate,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Store:
    require_writer(ctx)
    store = scoped_store(db, store_id, ctx)
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(store, field, value)
    log_action(db, ctx, "store.update", "store", store.id, data)
    db.commit()
    db.refresh(store)
    return store


@router.delete("/portfolios/{portfolio_id}", status_code=204)
def delete_portfolio(
    portfolio_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> None:
    require_admin(ctx)
    portfolio = scoped_portfolio(db, portfolio_id, ctx)
    for store in portfolio.stores:
        shutil.rmtree(settings.upload_dir / f"store_{store.id}", ignore_errors=True)
        for dispute in store.disputes:
            if dispute.letter_file_path:
                Path(dispute.letter_file_path).unlink(missing_ok=True)
    log_action(db, ctx, "portfolio.delete", "portfolio", portfolio.id)
    db.delete(portfolio)
    db.commit()


@router.delete("/stores/{store_id}", status_code=204)
def delete_store(
    store_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> None:
    require_admin(ctx)
    store = scoped_store(db, store_id, ctx)
    shutil.rmtree(settings.upload_dir / f"store_{store_id}", ignore_errors=True)
    for dispute in store.disputes:
        if dispute.letter_file_path:
            Path(dispute.letter_file_path).unlink(missing_ok=True)
    log_action(db, ctx, "store.delete", "store", store.id)
    db.delete(store)
    db.commit()


@router.get("/portfolios/{portfolio_id}/dashboard")
def portfolio_dashboard(
    portfolio_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Portfolio-level summary of overcharges, audit deadlines, and recoveries."""
    p = scoped_portfolio(db, portfolio_id, ctx)

    stores = db.query(Store).filter(Store.portfolio_id == portfolio_id).order_by(Store.id.asc()).all()
    today = date.today()

    total_billed = Decimal("0.00")
    total_overcharge = Decimal("0.00")
    total_recovered = Decimal("0.00")
    store_summaries: list[dict[str, object]] = []
    urgent_deadlines: list[dict[str, object]] = []

    for store in stores:
        rb = get_latest_rulebook_entity(db, store.id)
        stmts = (
            db.query(CamStatement)
            .filter(CamStatement.store_id == store.id)
            .order_by(CamStatement.billing_year.desc(), CamStatement.id.desc())
            .all()
        )
        store_billed = Decimal("0.00")
        store_overcharge = Decimal("0.00")
        latest_stmt_id: int | None = stmts[0].id if stmts else None
        latest_deadline: date | None = stmts[0].audit_deadline_date if stmts else None

        for st in stmts:
            store_billed += st.tenant_billed_total
            findings = db.query(AuditFinding).filter(AuditFinding.statement_id == st.id).all()
            store_overcharge += sum((f.overcharge_amount for f in findings), Decimal("0.00"))
            if st.audit_deadline_date is not None:
                days_left = (st.audit_deadline_date - today).days
                if days_left <= 30:
                    urgent_deadlines.append(
                        {
                            "store_id": store.id,
                            "store_name": store.name,
                            "statement_id": st.id,
                            "billing_year": st.billing_year,
                            "audit_deadline_date": st.audit_deadline_date.isoformat(),
                            "days_remaining": days_left,
                        }
                    )

        disputes = db.query(Dispute).filter(Dispute.store_id == store.id).all()
        store_recovered = sum((d.recovered_amount for d in disputes), Decimal("0.00"))

        total_billed += store_billed
        total_overcharge += store_overcharge
        total_recovered += store_recovered

        store_summaries.append(
            {
                "store_id": store.id,
                "name": store.name,
                "store_code": store.store_code,
                "landlord_name": store.landlord_name,
                "has_rulebook": rb is not None,
                "rulebook_confirmed": rb.is_confirmed if rb else False,
                "rulebook_verified": rb.is_verified if rb else False,
                "rulebook_override": rb.verification_override if rb else False,
                "latest_statement_id": latest_stmt_id,
                "latest_audit_deadline": latest_deadline.isoformat() if latest_deadline else None,
                "total_billed": str(store_billed),
                "total_overcharge": str(store_overcharge),
                "recovered_amount": str(store_recovered),
            }
        )

    return {
        "portfolio": {
            "id": p.id,
            "organization_id": p.organization_id,
            "name": p.name,
            "owner_email": p.owner_email,
        },
        "total_stores": len(stores),
        "total_billed": str(total_billed),
        "total_overcharge": str(total_overcharge),
        "total_recovered": str(total_recovered),
        "urgent_deadlines": urgent_deadlines,
        "stores": store_summaries,
    }


@router.post("/portfolios/{portfolio_id}/audits/rerun")
def rerun_portfolio_audits(
    portfolio_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Re-run every stored statement in a portfolio against its current rulebook."""
    require_writer(ctx)
    scoped_portfolio(db, portfolio_id, ctx)
    statements = (
        db.query(CamStatement)
        .join(Store, CamStatement.store_id == Store.id)
        .filter(Store.portfolio_id == portfolio_id)
        .order_by(CamStatement.id.asc())
        .all()
    )
    rerun: list[dict[str, object]] = []
    failed: list[dict[str, object]] = []
    total_overcharge = Decimal("0.00")
    for statement in statements:
        try:
            summary = rerun_statement_audit(db, statement)
            total_overcharge += summary.total_overcharge
            rerun.append(
                {
                    "statement_id": statement.id,
                    "store_id": statement.store_id,
                    "billing_year": statement.billing_year,
                    "total_overcharge": str(summary.total_overcharge),
                    "violation_count": summary.violation_count,
                }
            )
        except RulebookGateError as exc:
            failed.append(
                {
                    "statement_id": statement.id,
                    "store_id": statement.store_id,
                    "code": exc.code,
                    "message": str(exc),
                }
            )
        except ValueError as exc:
            failed.append(
                {
                    "statement_id": statement.id,
                    "store_id": statement.store_id,
                    "code": "RERUN_FAILED",
                    "message": str(exc),
                }
            )
    log_action(
        db,
        ctx,
        "portfolio.rerun_audits",
        "portfolio",
        portfolio_id,
        {"rerun": len(rerun), "failed": len(failed)},
    )
    db.commit()
    return {
        "rerun_count": len(rerun),
        "failed_count": len(failed),
        "total_overcharge": str(total_overcharge),
        "statements": rerun,
        "failed": failed,
    }


@router.get("/portfolios/{portfolio_id}/benchmarks")
def portfolio_benchmarks(
    portfolio_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Landlord-level billed, overcharge, and recovery benchmarks."""
    scoped_portfolio(db, portfolio_id, ctx)
    stores = db.query(Store).filter(Store.portfolio_id == portfolio_id).all()
    buckets: dict[str, dict[str, object]] = {}
    for store in stores:
        key = store.landlord_name or "Unknown landlord"
        bucket = buckets.setdefault(
            key,
            {
                "landlord_name": key,
                "store_count": 0,
                "billed": Decimal("0.00"),
                "overcharge": Decimal("0.00"),
                "recovered": Decimal("0.00"),
            },
        )
        bucket["store_count"] = int(bucket["store_count"]) + 1
        statements = db.query(CamStatement).filter(CamStatement.store_id == store.id).all()
        for statement in statements:
            bucket["billed"] = Decimal(bucket["billed"]) + statement.tenant_billed_total
            findings = (
                db.query(AuditFinding)
                .filter(AuditFinding.statement_id == statement.id)
                .all()
            )
            bucket["overcharge"] = Decimal(bucket["overcharge"]) + sum(
                (finding.overcharge_amount for finding in findings), Decimal("0.00")
            )
        disputes = db.query(Dispute).filter(Dispute.store_id == store.id).all()
        bucket["recovered"] = Decimal(bucket["recovered"]) + sum(
            (dispute.recovered_amount for dispute in disputes), Decimal("0.00")
        )

    landlords: list[dict[str, object]] = []
    for bucket in buckets.values():
        billed = Decimal(bucket["billed"])
        overcharge = Decimal(bucket["overcharge"])
        landlords.append(
            {
                "landlord_name": bucket["landlord_name"],
                "store_count": bucket["store_count"],
                "total_billed": str(billed),
                "total_overcharge": str(overcharge),
                "total_recovered": str(bucket["recovered"]),
                "leakage_pct": (
                    str((overcharge / billed * Decimal("100")).quantize(Decimal("0.01")))
                    if billed > 0
                    else "0.00"
                ),
            }
        )
    landlords.sort(key=lambda item: Decimal(str(item["total_overcharge"])), reverse=True)
    return {"portfolio_id": portfolio_id, "landlords": landlords}


@router.post("/demo/seed", response_model=PortfolioRead)
def seed_demo(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Portfolio:
    """Populate a ready-to-demo 3-store portfolio with sample PDFs and audited overcharges."""
    require_writer(ctx)
    return seed_demo_portfolio(db, organization_id=ctx.organization_id)
