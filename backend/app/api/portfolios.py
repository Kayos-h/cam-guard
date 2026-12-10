"""Portfolio, store, dashboard aggregation, and demo seed endpoints."""

from datetime import date
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.entities import AuditFinding, CamStatement, Dispute, Portfolio, Store
from app.services.audit_workflow import get_latest_rulebook_entity, seed_demo_portfolio


router = APIRouter(tags=["portfolios"])


class PortfolioCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    owner_email: str | None = None


class PortfolioRead(BaseModel):
    id: int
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


@router.post("/portfolios", response_model=PortfolioRead, status_code=201)
def create_portfolio(payload: PortfolioCreate, db: Session = Depends(get_db)) -> Portfolio:
    p = Portfolio(name=payload.name, owner_email=payload.owner_email)
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


@router.get("/portfolios", response_model=list[PortfolioRead])
def list_portfolios(db: Session = Depends(get_db)) -> list[Portfolio]:
    return db.query(Portfolio).order_by(Portfolio.id.asc()).all()


@router.get("/portfolios/{portfolio_id}", response_model=PortfolioRead)
def get_portfolio(portfolio_id: int, db: Session = Depends(get_db)) -> Portfolio:
    p = db.get(Portfolio, portfolio_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Portfolio not found")
    return p


@router.post("/portfolios/{portfolio_id}/stores", response_model=StoreRead, status_code=201)
def create_store(portfolio_id: int, payload: StoreCreate, db: Session = Depends(get_db)) -> Store:
    p = db.get(Portfolio, portfolio_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Portfolio not found")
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
    db.commit()
    db.refresh(store)
    return store


@router.get("/portfolios/{portfolio_id}/stores", response_model=list[StoreRead])
def list_portfolio_stores(portfolio_id: int, db: Session = Depends(get_db)) -> list[Store]:
    p = db.get(Portfolio, portfolio_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Portfolio not found")
    return db.query(Store).filter(Store.portfolio_id == portfolio_id).order_by(Store.id.asc()).all()


@router.get("/stores/{store_id}", response_model=StoreRead)
def get_store(store_id: int, db: Session = Depends(get_db)) -> Store:
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    return store


@router.get("/portfolios/{portfolio_id}/dashboard")
def portfolio_dashboard(portfolio_id: int, db: Session = Depends(get_db)) -> dict[str, object]:
    """Portfolio-level summary of overcharges, audit deadlines, and recoveries."""
    p = db.get(Portfolio, portfolio_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Portfolio not found")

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
                "latest_statement_id": latest_stmt_id,
                "latest_audit_deadline": latest_deadline.isoformat() if latest_deadline else None,
                "total_billed": str(store_billed),
                "total_overcharge": str(store_overcharge),
                "recovered_amount": str(store_recovered),
            }
        )

    return {
        "portfolio": {"id": p.id, "name": p.name, "owner_email": p.owner_email},
        "total_stores": len(stores),
        "total_billed": str(total_billed),
        "total_overcharge": str(total_overcharge),
        "total_recovered": str(total_recovered),
        "urgent_deadlines": urgent_deadlines,
        "stores": store_summaries,
    }


@router.post("/demo/seed", response_model=PortfolioRead)
def seed_demo(db: Session = Depends(get_db)) -> Portfolio:
    """Populate a ready-to-demo 3-store portfolio with sample PDFs and audited overcharges."""
    return seed_demo_portfolio(db)
