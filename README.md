# CAM Guard

**Tenant-Side CAM & Commercial Lease Overcharge Auditor** for multi-unit operators.

## Architecture (Complete)
1. **Section 1 (Foundation):** FastAPI + SQLAlchemy + strict Pydantic schemas with mandatory clause citations.
2. **Section 2 (PDF Ingestion & Sample Fixtures):** PyMuPDF + `pdfplumber` parser, bounding-box quote locator, and 7 synthetic Lease/Amendment/CAM PDFs in `data/samples/`.
3. **Section 3 (AI Lease Abstraction):** Local `DeepSeek-R1-0528-Qwen3-8B` (Ollama/GGUF) extractor + chronological Amendment Merger.
4. **Section 4 (Deterministic Audit Engine):** Pure `Decimal` math checks (pro-rata share, controllable CAM cap, admin fee cap, excluded CapEx, audit window alerts).
5. **Section 5 (Dispute Package & REST APIs):** Portfolio dashboard APIs + clause-cited Dispute Letter Markdown & PDF export.
6. **Section 6 (Next.js Frontend & Side-by-Side PDF Proof Viewer):** Portfolio dashboard, rulebook verification, recovery tracker, and PDF.js canvas highlighter.

## Quick Start

### 1. Run Both Backend & Frontend
```powershell
.\scripts\start_dev.ps1
```
- **Web App:** `http://localhost:3000` (click **Load 3-Store Demo Portfolio** on first launch!)
- **API Docs:** `http://127.0.0.1:8000/docs`

### 2. Optional: Register Cached Local DeepSeek-R1 Model in Ollama
```powershell
.\scripts\setup_local_ollama.ps1
```

### 3. Run Verification Tests
```powershell
cd backend
python -m pytest -v
```
