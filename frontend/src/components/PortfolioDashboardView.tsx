"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  DollarSign,
  Plus,
  RefreshCw,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";
import type { LandlordBenchmark, PortfolioDashboard } from "@/lib/types";
import { api, formatMoney } from "@/lib/api";

interface PortfolioDashboardViewProps {
  dashboard: PortfolioDashboard;
  onSelectStore: (storeId: number) => void;
  onOpenNewStore: () => void;
  onRefresh: () => Promise<void>;
  readOnly?: boolean;
}

export function PortfolioDashboardView({
  dashboard,
  onSelectStore,
  onOpenNewStore,
  onRefresh,
  readOnly,
}: PortfolioDashboardViewProps) {
  const totalBilled = Number(dashboard.total_billed);
  const totalOvercharge = Number(dashboard.total_overcharge);
  const totalRecovered = Number(dashboard.total_recovered);
  const leakagePct = totalBilled > 0 ? ((totalOvercharge / totalBilled) * 100).toFixed(1) : "0.0";
  const [rerunning, setRerunning] = useState(false);
  const [benchmarks, setBenchmarks] = useState<LandlordBenchmark[]>([]);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .getPortfolioBenchmarks(dashboard.portfolio.id)
      .then((result) => {
        if (!cancelled) setBenchmarks(result.landlords);
      })
      .catch(() => {
        if (!cancelled) setBenchmarks([]);
      });
    return () => {
      cancelled = true;
    };
  }, [dashboard.portfolio.id]);

  async function handleBulkRerun() {
    setRerunning(true);
    setNotice(null);
    try {
      const result = await api.rerunPortfolioAudits(dashboard.portfolio.id);
      setNotice(
        `Re-audited ${result.rerun_count} statement(s) · $${Number(
          result.total_overcharge
        ).toLocaleString(undefined, { minimumFractionDigits: 2 })} overcharge` +
          (result.failed_count ? ` · ${result.failed_count} could not be re-audited` : "")
      );
      await onRefresh();
      const refreshed = await api.getPortfolioBenchmarks(dashboard.portfolio.id);
      setBenchmarks(refreshed.landlords);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Bulk re-audit failed");
    } finally {
      setRerunning(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-bold tracking-tight text-slate-900">
              {dashboard.portfolio.name}
            </h1>
            <span className="rounded-full bg-slate-200/80 px-2.5 py-0.5 text-xs font-medium text-slate-700">
              {dashboard.total_stores} Locations
            </span>
          </div>
          <p className="mt-1 text-sm text-slate-500">
            Portfolio-wide CAM reconciliation audit &amp; landlord overcharge recovery
          </p>
        </div>
        {!readOnly && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={handleBulkRerun}
              disabled={rerunning}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-surface px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50 disabled:opacity-50"
            >
              <RefreshCw className={`h-4 w-4 ${rerunning ? "animate-spin" : ""}`} />
              {rerunning ? "Re-auditing..." : "Re-audit Portfolio"}
            </button>
            <button
              onClick={onOpenNewStore}
              className="inline-flex items-center gap-2 rounded-lg bg-strong px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-strong-hover"
            >
              <Plus className="h-4 w-4" />
              Add Location
            </button>
          </div>
        )}
      </div>

      {notice && (
        <div className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2.5 text-xs text-indigo-800">
          {notice}
        </div>
      )}

      {/* KPI Grid */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-surface p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
              Total CAM Billed
            </span>
            <div className="rounded-lg bg-slate-100 p-2 text-slate-600">
              <DollarSign className="h-4 w-4" />
            </div>
          </div>
          <p className="tabular-nums mt-3 text-2xl font-bold text-slate-900">
            {formatMoney(totalBilled)}
          </p>
          <p className="mt-1 text-xs text-slate-500">Across {dashboard.total_stores} active leases</p>
        </div>

        <div className="rounded-xl border border-rose-200/80 bg-gradient-to-br from-surface to-rose-50/40 p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold tracking-wide text-rose-700 uppercase">
              Overcharges Found
            </span>
            <div className="rounded-lg bg-rose-100 p-2 text-rose-600">
              <ShieldAlert className="h-4 w-4" />
            </div>
          </div>
          <p className="tabular-nums mt-3 text-2xl font-bold text-rose-600">
            {formatMoney(totalOvercharge)}
          </p>
          <p className="mt-1 text-xs font-medium text-rose-600/80">
            {leakagePct}% of total CAM spend disputed
          </p>
        </div>

        <div className="rounded-xl border border-emerald-200/80 bg-gradient-to-br from-surface to-emerald-50/40 p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold tracking-wide text-emerald-700 uppercase">
              Credits Recovered
            </span>
            <div className="rounded-lg bg-emerald-100 p-2 text-emerald-600">
              <TrendingUp className="h-4 w-4" />
            </div>
          </div>
          <p className="tabular-nums mt-3 text-2xl font-bold text-emerald-600">
            {formatMoney(totalRecovered)}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {totalOvercharge > 0
              ? `${((totalRecovered / totalOvercharge) * 100).toFixed(0)}% of identified leakage`
              : "No pending disputes"}
          </p>
        </div>

        <div className="rounded-xl border border-amber-200/80 bg-gradient-to-br from-surface to-amber-50/40 p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold tracking-wide text-amber-700 uppercase">
              Audit Deadlines
            </span>
            <div className="rounded-lg bg-amber-100 p-2 text-amber-600">
              <Clock className="h-4 w-4" />
            </div>
          </div>
          <p className="tabular-nums mt-3 text-2xl font-bold text-amber-700">
            {dashboard.urgent_deadlines.length} Urgent
          </p>
          <p className="mt-1 text-xs text-slate-500">Windows closing within 30 days</p>
        </div>
      </div>

      {/* Urgent Deadlines Banner */}
      {dashboard.urgent_deadlines.length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50/80 p-4">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
            <div className="flex-1">
              <h3 className="text-sm font-semibold text-amber-900">
                Action Required: Lease Audit Dispute Windows Closing Soon
              </h3>
              <div className="mt-2 flex flex-wrap gap-2">
                {dashboard.urgent_deadlines.map((d) => (
                  <button
                    key={d.statement_id}
                    onClick={() => onSelectStore(d.store_id)}
                    className="inline-flex items-center gap-2 rounded-lg border border-amber-300 bg-surface px-3 py-1.5 text-xs font-medium text-amber-900 shadow-2xs transition hover:bg-amber-100"
                  >
                    <span className="font-semibold">{d.store_name}</span>
                    <span className="text-amber-700">
                      {d.days_remaining < 0
                        ? `Expired ${-d.days_remaining}d ago`
                        : `${d.days_remaining}d left (${d.audit_deadline_date})`}
                    </span>
                    <ArrowRight className="h-3 w-3" />
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Leakage Breakdown Visual */}
      <div className="rounded-xl border border-slate-200 bg-surface p-5 shadow-xs">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              Overcharge Exposure by Location
            </h2>
            <p className="text-xs text-slate-500">
              Compliant CAM spend vs. overbilled leakage across your stores
            </p>
          </div>
          <div className="flex items-center gap-4 text-xs text-slate-600">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-slate-200" /> Compliant
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-rose-500" /> Overcharge
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-emerald-500" /> Recovered
            </span>
          </div>
        </div>
        <div className="space-y-3">
          {dashboard.stores.map((s) => {
            const billed = Number(s.total_billed);
            const over = Number(s.total_overcharge);
            const rec = Math.min(Number(s.recovered_amount), over);
            const openOver = Math.max(0, over - rec);
            const compliant = Math.max(0, billed - over);
            const safeDiv = billed > 0 ? billed : 1;

            return (
              <div
                key={s.store_id}
                onClick={() => onSelectStore(s.store_id)}
                className="cursor-pointer rounded-lg p-2 transition hover:bg-slate-50"
              >
                <div className="mb-1.5 flex items-center justify-between text-xs">
                  <span className="font-medium text-slate-800">
                    {s.name}{" "}
                    <span className="text-slate-400">({s.landlord_name || "Landlord"})</span>
                  </span>
                  <span className="tabular-nums font-semibold text-slate-700">
                    {over > 0 ? (
                      <span className="text-rose-600">{formatMoney(over)} overbilled</span>
                    ) : (
                      <span className="text-emerald-600">0 violations</span>
                    )}{" "}
                    <span className="font-normal text-slate-400">of {formatMoney(billed)}</span>
                  </span>
                </div>
                <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    style={{ width: `${(compliant / safeDiv) * 100}%` }}
                    className="bg-slate-300 transition-all"
                  />
                  <div
                    style={{ width: `${(rec / safeDiv) * 100}%` }}
                    className="bg-emerald-500 transition-all"
                  />
                  <div
                    style={{ width: `${(openOver / safeDiv) * 100}%` }}
                    className="bg-rose-500 transition-all"
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Landlord Benchmarks */}
      {benchmarks.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-xs">
          <div className="border-b border-slate-200 px-5 py-4">
            <h2 className="text-sm font-semibold text-slate-900">Landlord Benchmarks</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Overcharge and recovery performance grouped by landlord.
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                <tr>
                  <th className="px-5 py-2.5">Landlord</th>
                  <th className="px-5 py-2.5 text-right">Stores</th>
                  <th className="px-5 py-2.5 text-right">Billed</th>
                  <th className="px-5 py-2.5 text-right">Overcharge</th>
                  <th className="px-5 py-2.5 text-right">Leakage</th>
                  <th className="px-5 py-2.5 text-right">Recovered</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {benchmarks.map((row) => (
                  <tr key={row.landlord_name}>
                    <td className="px-5 py-2.5 font-medium text-slate-800">
                      {row.landlord_name}
                    </td>
                    <td className="tabular-nums px-5 py-2.5 text-right text-slate-600">
                      {row.store_count}
                    </td>
                    <td className="tabular-nums px-5 py-2.5 text-right font-mono text-slate-600">
                      {formatMoney(row.total_billed)}
                    </td>
                    <td className="tabular-nums px-5 py-2.5 text-right font-mono font-semibold text-rose-600">
                      {formatMoney(row.total_overcharge)}
                    </td>
                    <td className="tabular-nums px-5 py-2.5 text-right font-mono text-slate-600">
                      {row.leakage_pct}%
                    </td>
                    <td className="tabular-nums px-5 py-2.5 text-right font-mono text-emerald-700">
                      {formatMoney(row.total_recovered)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Stores Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-xs">
        <div className="border-b border-slate-200 px-5 py-4">
          <h2 className="text-sm font-semibold text-slate-900">Locations &amp; Audit Status</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50/80 text-xs font-semibold tracking-wide text-slate-500 uppercase">
              <tr>
                <th className="px-5 py-3">Location</th>
                <th className="px-5 py-3">Landlord</th>
                <th className="px-5 py-3">Rulebook</th>
                <th className="px-5 py-3 text-right">Billed</th>
                <th className="px-5 py-3 text-right">Overcharge</th>
                <th className="px-5 py-3 text-right">Recovered</th>
                <th className="px-5 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {dashboard.stores.map((s) => {
                const over = Number(s.total_overcharge);
                return (
                  <tr
                    key={s.store_id}
                    onClick={() => onSelectStore(s.store_id)}
                    className="cursor-pointer transition hover:bg-slate-50/90"
                  >
                    <td className="px-5 py-3.5">
                      <div className="font-semibold text-slate-900">{s.name}</div>
                      <div className="text-xs text-slate-500">{s.store_code || "—"}</div>
                    </td>
                    <td className="px-5 py-3.5 text-xs text-slate-600">
                      {s.landlord_name || "—"}
                    </td>
                    <td className="px-5 py-3.5">
                      {s.rulebook_confirmed && s.rulebook_verified ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-emerald-200">
                          <CheckCircle2 className="h-3 w-3" /> Verified
                        </span>
                      ) : s.rulebook_confirmed && s.rulebook_override ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-800 ring-1 ring-amber-200">
                          <ShieldAlert className="h-3 w-3" /> Override
                        </span>
                      ) : s.has_rulebook ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700 ring-1 ring-indigo-200">
                          Awaiting Confirmation
                        </span>
                      ) : (
                        <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-500">
                          Pending Lease
                        </span>
                      )}
                    </td>
                    <td className="tabular-nums px-5 py-3.5 text-right font-mono text-xs text-slate-700">
                      {formatMoney(s.total_billed)}
                    </td>
                    <td className="tabular-nums px-5 py-3.5 text-right font-mono text-xs font-semibold">
                      {over > 0 ? (
                        <span className="text-rose-600">{formatMoney(over)}</span>
                      ) : (
                        <span className="text-emerald-600">$0.00</span>
                      )}
                    </td>
                    <td className="tabular-nums px-5 py-3.5 text-right font-mono text-xs text-emerald-700">
                      {formatMoney(s.recovered_amount)}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 hover:text-indigo-500">
                        Inspect <ArrowRight className="h-3.5 w-3.5" />
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
