"use client";

import {
  Database,
  FolderPlus,
  LayoutDashboard,
  LogOut,
  ShieldCheck,
  Store as StoreIcon,
} from "lucide-react";
import type { AuthUser, LlmStatus, Portfolio, StoreDashboardSummary } from "@/lib/types";
import { formatMoney } from "@/lib/api";
import { ThemeToggle } from "@/components/ThemeToggle";

interface SidebarProps {
  portfolios: Portfolio[];
  selectedPortfolioId: number | null;
  stores: StoreDashboardSummary[];
  selectedStoreId: number | null;
  llmStatus: LlmStatus | null;
  seedingDemo: boolean;
  onSelectPortfolio: (id: number) => void;
  onSelectStore: (storeId: number | null) => void;
  onOpenNewPortfolio: () => void;
  onLoadDemo: () => void;
  user?: AuthUser | null;
  readOnly?: boolean;
  onLogout?: () => void;
}

export function Sidebar({
  portfolios,
  selectedPortfolioId,
  stores,
  selectedStoreId,
  llmStatus,
  seedingDemo,
  onSelectPortfolio,
  onSelectStore,
  onOpenNewPortfolio,
  onLoadDemo,
  user,
  readOnly,
  onLogout,
}: SidebarProps) {
  return (
    <aside className="flex h-screen w-64 shrink-0 flex-col border-r border-slate-200 bg-surface text-slate-700">
      {/* Brand Header */}
      <div className="flex items-center gap-2.5 border-b border-slate-200 px-4 py-4">
        <div className="flex h-7 w-7 items-center justify-center rounded-md bg-strong text-white">
          <ShieldCheck className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <span className="text-sm font-semibold tracking-tight text-slate-900">LeaseLens</span>
          <p className="text-[11px] text-slate-500">Lease Audit &amp; Recovery</p>
        </div>
        <ThemeToggle />
      </div>

      {/* Portfolio Selector */}
      <div className="border-b border-slate-200 px-4 py-3">
        <div className="mb-1.5 flex items-center justify-between">
          <span className="text-[11px] font-medium text-slate-500">Portfolio</span>
          {!readOnly && (
            <button
              onClick={onOpenNewPortfolio}
              className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-600 hover:text-slate-900"
            >
              <FolderPlus className="h-3 w-3" />
              New
            </button>
          )}
        </div>
        {portfolios.length > 0 ? (
          <select
            value={selectedPortfolioId ?? ""}
            onChange={(e) => onSelectPortfolio(Number(e.target.value))}
            className="w-full rounded-md border border-slate-300 bg-surface px-2.5 py-1.5 text-xs font-medium text-slate-900 outline-none focus:border-slate-900"
          >
            {portfolios.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        ) : (
          <p className="text-xs text-slate-400">No portfolios</p>
        )}
      </div>

      {/* Navigation */}
      <div className="flex-1 overflow-y-auto px-3 py-3">
        <button
          onClick={() => onSelectStore(null)}
          className={`mb-4 flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left text-xs font-medium transition ${
            selectedStoreId === null
              ? "bg-slate-100 text-slate-900"
              : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
          }`}
        >
          <LayoutDashboard className="h-3.5 w-3.5 text-slate-500" />
          Overview
        </button>

        <div className="mb-1.5 px-2.5">
          <span className="text-[11px] font-medium text-slate-400">
            Locations ({stores.length})
          </span>
        </div>

        <div className="space-y-0.5">
          {stores.map((s) => {
            const overcharge = Number(s.total_overcharge);
            const isSelected = selectedStoreId === s.store_id;
            return (
              <button
                key={s.store_id}
                onClick={() => onSelectStore(s.store_id)}
                className={`flex w-full items-center justify-between rounded-md px-2.5 py-2 text-left transition ${
                  isSelected
                    ? "bg-slate-100 text-slate-900"
                    : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                }`}
              >
                <div className="min-w-0 pr-2">
                  <div className="flex items-center gap-2">
                    <StoreIcon className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                    <span className="truncate text-xs font-medium">{s.name}</span>
                  </div>
                  <span className="block pl-5.5 text-[10px] text-slate-400">
                    {s.store_code || "Location"}
                  </span>
                </div>
                {overcharge > 0 ? (
                  <span className="tabular-nums shrink-0 font-mono text-[11px] font-semibold text-rose-600">
                    {formatMoney(overcharge)}
                  </span>
                ) : s.latest_statement_id ? (
                  <span className="shrink-0 text-[11px] font-medium text-emerald-700">Clean</span>
                ) : (
                  <span className="shrink-0 text-[10px] text-slate-400">Setup</span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* Footer */}
      <div className="space-y-2.5 border-t border-slate-200 p-3">
        {user && (
          <div className="flex items-center justify-between gap-2 rounded-md border border-slate-200 bg-slate-50 px-2.5 py-2">
            <div className="min-w-0">
              <p className="truncate text-[11px] font-medium text-slate-700">{user.email}</p>
              <p className="truncate text-[10px] text-slate-400 capitalize">
                {user.role} · {user.organization_name}
              </p>
            </div>
            {onLogout && (
              <button
                onClick={onLogout}
                title="Sign out"
                className="rounded-md p-1 text-slate-400 transition hover:bg-surface hover:text-rose-600"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        )}

        {!readOnly && (
          <button
            onClick={onLoadDemo}
            disabled={seedingDemo}
            className="flex w-full items-center justify-center gap-1.5 rounded-md border border-slate-300 bg-surface px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
          >
            <Database className="h-3.5 w-3.5 text-slate-500" />
            {seedingDemo ? "Loading Sample..." : "Load Sample Portfolio"}
          </button>
        )}

        <div className="flex items-center justify-between px-1 text-[11px] text-slate-500">
          <span>Engine</span>
          <span
            className="max-w-[9.5rem] truncate font-mono text-[10px] text-slate-600"
            title={llmStatus?.configured_model}
          >
            {llmStatus
              ? llmStatus.configured_provider === "openai_compat" || llmStatus.ollama_reachable
                ? llmStatus.configured_model
                : "local-deterministic"
              : "…"}
          </span>
        </div>
      </div>
    </aside>
  );
}
