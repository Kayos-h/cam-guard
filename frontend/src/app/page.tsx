"use client";

import { useCallback, useEffect, useState } from "react";
import { Building2, Database, ShieldCheck, X } from "lucide-react";
import { LoginView } from "@/components/LoginView";
import { PortfolioDashboardView } from "@/components/PortfolioDashboardView";
import { Sidebar } from "@/components/Sidebar";
import { StoreWorkspaceView } from "@/components/StoreWorkspaceView";
import { api } from "@/lib/api";
import { clearToken, getToken, setToken } from "@/lib/auth";
import type { AuthUser, LlmStatus, Portfolio, PortfolioDashboard } from "@/lib/types";

export default function HomePage() {
  const [portfolios, setPortfolios] = useState<Portfolio[]>([]);
  const [selectedPortfolioId, setSelectedPortfolioId] = useState<number | null>(null);
  const [dashboard, setDashboard] = useState<PortfolioDashboard | null>(null);
  const [selectedStoreId, setSelectedStoreId] = useState<number | null>(null);
  const [llmStatus, setLlmStatus] = useState<LlmStatus | null>(null);
  const [seedingDemo, setSeedingDemo] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [authEnabled, setAuthEnabled] = useState<boolean | null>(null);
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [authChecking, setAuthChecking] = useState<boolean>(true);
  const [authMessage, setAuthMessage] = useState("Checking session...");
  const [resetToken, setResetToken] = useState<string | null>(null);
  const [verifyToken, setVerifyToken] = useState<string | null>(null);

  const [showNewPortfolio, setShowNewPortfolio] = useState<boolean>(false);
  const [newPortfolioName, setNewPortfolioName] = useState<string>("");
  const [newPortfolioEmail, setNewPortfolioEmail] = useState<string>("");

  const [showNewStore, setShowNewStore] = useState<boolean>(false);
  const [newStoreName, setNewStoreName] = useState<string>("");
  const [newStoreCode, setNewStoreCode] = useState<string>("");
  const [newStoreLandlord, setNewStoreLandlord] = useState<string>("");

  const refreshPortfolioData = useCallback(
    async (preferredPortfolioId?: number | null) => {
      setError(null);
      try {
        const [list, llm] = await Promise.all([
          api.listPortfolios(),
          api.getLlmStatus().catch(() => null),
        ]);
        setPortfolios(list);
        if (llm) setLlmStatus(llm);

        const targetId =
          preferredPortfolioId ??
          (selectedPortfolioId && list.some((p) => p.id === selectedPortfolioId)
            ? selectedPortfolioId
            : list[0]?.id ?? null);

        setSelectedPortfolioId(targetId);
        if (targetId) {
          const dash = await api.getPortfolioDashboard(targetId);
          setDashboard(dash);
        } else {
          setDashboard(null);
        }
      } catch (err) {
        setError(
          err instanceof Error
            ? err.message
            : "Cannot reach LeaseLens API at http://127.0.0.1:8000"
        );
      } finally {
        setLoading(false);
      }
    },
    [selectedPortfolioId]
  );

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    setResetToken(params.get("reset_token"));
    setVerifyToken(params.get("verify_token"));
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function bootstrapAuth() {
      try {
        const params = new URLSearchParams(window.location.search);
        if (params.get("demo") === "1") {
          setAuthMessage("Preparing your read-only demo...");
          try {
            clearToken();
            const demo = await api.startDemo();
            setToken(demo.access_token);
            const user = await api.me();
            if (!cancelled) {
              setAuthUser(user);
              setAuthEnabled(true);
              window.history.replaceState({}, "", window.location.pathname);
            }
            return;
          } catch (err) {
            if (!cancelled) {
              setError(err instanceof Error ? err.message : "Could not start the demo");
              setAuthEnabled(true);
            }
            return;
          }
        }
        const config = await api.authConfig();
        if (cancelled) return;
        setAuthEnabled(config.enabled);
        if (config.enabled) {
          if (getToken()) {
            try {
              const user = await api.me();
              if (!cancelled) setAuthUser(user);
            } catch {
              clearToken();
            }
          }
        } else {
          try {
            const user = await api.me();
            if (!cancelled) setAuthUser(user);
          } catch {
            // Local-dev identity is optional; data loading will surface any API issue.
          }
        }
      } catch {
        if (!cancelled) setAuthEnabled(true);
      } finally {
        if (!cancelled) setAuthChecking(false);
      }
    }
    bootstrapAuth();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    function handleUnauthorized() {
      setAuthUser(null);
      setPortfolios([]);
      setDashboard(null);
      setSelectedStoreId(null);
      setSelectedPortfolioId(null);
    }
    window.addEventListener("camguard:unauthorized", handleUnauthorized);
    return () => window.removeEventListener("camguard:unauthorized", handleUnauthorized);
  }, []);

  useEffect(() => {
    if (authChecking) return;
    if (authEnabled === true && !authUser) return;
    refreshPortfolioData();
  }, [authChecking, authEnabled, authUser, refreshPortfolioData]);

  function handleAuthenticated(user: AuthUser) {
    setAuthUser(user);
    setError(null);
    setLoading(true);
  }

  function handleLogout() {
    clearToken();
    setAuthUser(null);
    setPortfolios([]);
    setDashboard(null);
    setSelectedPortfolioId(null);
    setSelectedStoreId(null);
    setLoading(true);
  }

  async function handleSelectPortfolio(id: number) {
    setSelectedPortfolioId(id);
    setSelectedStoreId(null);
    const dash = await api.getPortfolioDashboard(id);
    setDashboard(dash);
  }

  async function handleLoadDemo() {
    setSeedingDemo(true);
    setError(null);
    try {
      const demoPortfolio = await api.seedDemoPortfolio();
      setSelectedStoreId(null);
      await refreshPortfolioData(demoPortfolio.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sample portfolio");
    } finally {
      setSeedingDemo(false);
    }
  }

  async function handleCreatePortfolio(e: React.FormEvent) {
    e.preventDefault();
    if (!newPortfolioName.trim()) return;
    const p = await api.createPortfolio(
      newPortfolioName.trim(),
      newPortfolioEmail.trim() || undefined
    );
    setNewPortfolioName("");
    setNewPortfolioEmail("");
    setShowNewPortfolio(false);
    setSelectedStoreId(null);
    await refreshPortfolioData(p.id);
  }

  async function handleCreateStore(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedPortfolioId || !newStoreName.trim()) return;
    const store = await api.createStore(selectedPortfolioId, {
      name: newStoreName.trim(),
      store_code: newStoreCode.trim() || undefined,
      landlord_name: newStoreLandlord.trim() || undefined,
    });
    setNewStoreName("");
    setNewStoreCode("");
    setNewStoreLandlord("");
    setShowNewStore(false);
    await refreshPortfolioData(selectedPortfolioId);
    setSelectedStoreId(store.id);
  }

  const activeStoreSummary =
    dashboard?.stores.find((s) => s.store_id === selectedStoreId) ?? null;

  if (authChecking) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#F9FAFB] text-sm text-slate-500">
        {authMessage}
      </div>
    );
  }

  if (authEnabled && !authUser) {
    return (
      <LoginView
        onAuthenticated={handleAuthenticated}
        resetToken={resetToken}
        verifyToken={verifyToken}
      />
    );
  }

  return (
    <div className="flex h-screen overflow-hidden bg-[#F9FAFB]">
      <Sidebar
        portfolios={portfolios}
        selectedPortfolioId={selectedPortfolioId}
        stores={dashboard?.stores ?? []}
        selectedStoreId={selectedStoreId}
        llmStatus={llmStatus}
        seedingDemo={seedingDemo}
        onSelectPortfolio={handleSelectPortfolio}
        onSelectStore={setSelectedStoreId}
        onOpenNewPortfolio={() => setShowNewPortfolio(true)}
        onLoadDemo={handleLoadDemo}
        user={authUser}
        readOnly={authUser?.role === "viewer"}
        onLogout={authEnabled ? handleLogout : undefined}
      />

      <main className="flex-1 overflow-y-auto px-6 py-6 lg:px-10">
        <div className="mx-auto max-w-7xl">
          {authUser?.role === "viewer" && (
            <div className="mb-5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-3 text-xs text-indigo-900">
              <span>
                You are in the LeaseLens read-only demo. Explore the dashboard, audit findings,
                and PDF proof viewer.
              </span>
              <button
                onClick={handleLogout}
                className="rounded-md bg-indigo-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-indigo-500"
              >
                Create my own account
              </button>
            </div>
          )}
          {error && (
            <div className="mb-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
              <span className="font-semibold">Connection error:</span> {error}
            </div>
          )}

          {loading ? (
            <div className="flex h-64 items-center justify-center text-sm text-slate-500">
              Loading workspace...
            </div>
          ) : activeStoreSummary ? (
            <StoreWorkspaceView
              storeSummary={activeStoreSummary}
              onBackToPortfolio={() => setSelectedStoreId(null)}
              onPortfolioRefresh={() => refreshPortfolioData(selectedPortfolioId)}
              readOnly={authUser?.role === "viewer"}
            />
          ) : dashboard ? (
            <PortfolioDashboardView
              dashboard={dashboard}
              onSelectStore={(id) => setSelectedStoreId(id)}
              onOpenNewStore={() => setShowNewStore(true)}
              onRefresh={() => refreshPortfolioData(selectedPortfolioId)}
              readOnly={authUser?.role === "viewer"}
            />
          ) : (
            <div className="mx-auto mt-16 max-w-lg rounded-lg border border-slate-200 bg-white p-8">
              <div className="mb-4 flex h-10 w-10 items-center justify-center rounded-md bg-slate-900 text-white">
                <ShieldCheck className="h-5 w-5" />
              </div>
              <h1 className="text-lg font-semibold text-slate-900">LeaseLens</h1>
              <p className="mt-1.5 text-sm leading-relaxed text-slate-600">
                Upload commercial lease PDFs and annual landlord CAM reconciliations to audit
                proportionate share math, expense caps, and excluded capital pass-throughs.
              </p>
              <div className="mt-6 flex flex-wrap gap-3">
                <button
                  onClick={handleLoadDemo}
                  disabled={seedingDemo}
                  className="inline-flex items-center gap-2 rounded-md bg-slate-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:opacity-50"
                >
                  <Database className="h-3.5 w-3.5" />
                  {seedingDemo ? "Loading Sample..." : "Load Sample Portfolio"}
                </button>
                <button
                  onClick={() => setShowNewPortfolio(true)}
                  className="inline-flex items-center gap-2 rounded-md border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
                >
                  <Building2 className="h-3.5 w-3.5" />
                  Create Portfolio
                </button>
              </div>
            </div>
          )}
        </div>
      </main>

      {showNewPortfolio && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/40 p-4">
          <div className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-6 shadow-lg">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Create Portfolio</h2>
              <button
                onClick={() => setShowNewPortfolio(false)}
                className="text-slate-400 hover:text-slate-600"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleCreatePortfolio} className="space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  Operator / Group Name
                </label>
                <input
                  required
                  value={newPortfolioName}
                  onChange={(e) => setNewPortfolioName(e.target.value)}
                  placeholder="Summit Dental Partners"
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-900"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  Controller Email (Optional)
                </label>
                <input
                  type="email"
                  value={newPortfolioEmail}
                  onChange={(e) => setNewPortfolioEmail(e.target.value)}
                  placeholder="cfo@summitdental.com"
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-900"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowNewPortfolio(false)}
                  className="rounded-md border border-slate-300 px-3.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="rounded-md bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
                >
                  Create
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {showNewStore && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/40 p-4">
          <div className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-6 shadow-lg">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Add Location</h2>
              <button
                onClick={() => setShowNewStore(false)}
                className="text-slate-400 hover:text-slate-600"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleCreateStore} className="space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  Location Name
                </label>
                <input
                  required
                  value={newStoreName}
                  onChange={(e) => setNewStoreName(e.target.value)}
                  placeholder="Westgate Plaza #04"
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-900"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Store Code</label>
                <input
                  value={newStoreCode}
                  onChange={(e) => setNewStoreCode(e.target.value)}
                  placeholder="SDP-004"
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-900"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  Landlord Name
                </label>
                <input
                  value={newStoreLandlord}
                  onChange={(e) => setNewStoreLandlord(e.target.value)}
                  placeholder="Westgate Retail Properties LLC"
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-900"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowNewStore(false)}
                  className="rounded-md border border-slate-300 px-3.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="rounded-md bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
                >
                  Add Location
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
