"use client";

import { useState } from "react";
import { CheckCircle2, Download, FileSignature, Send } from "lucide-react";
import type { Dispute } from "@/lib/types";
import { api, formatMoney } from "@/lib/api";

interface DisputePanelProps {
  statementId: number | null;
  disputes: Dispute[];
  onRefresh: () => Promise<void>;
}

const STATUS_STEPS: Dispute["status"][] = ["drafted", "sent", "negotiating", "credited"];

export function DisputePanel({ statementId, disputes, onRefresh }: DisputePanelProps) {
  const [generating, setGenerating] = useState(false);
  const [savingId, setSavingId] = useState<number | null>(null);
  const [recoveredInputs, setRecoveredInputs] = useState<Record<number, string>>({});
  const [error, setError] = useState<string | null>(null);

  async function handleGenerate() {
    if (!statementId) return;
    setGenerating(true);
    setError(null);
    try {
      await api.generateDispute(statementId);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate dispute");
    } finally {
      setGenerating(false);
    }
  }

  async function handleStatusUpdate(dispute: Dispute, newStatus: Dispute["status"]) {
    setSavingId(dispute.id);
    setError(null);
    try {
      const amt =
        recoveredInputs[dispute.id] ??
        (newStatus === "credited" && Number(dispute.recovered_amount) === 0
          ? dispute.total_claimed_overcharge
          : dispute.recovered_amount);
      await api.updateDispute(dispute.id, { status: newStatus, recovered_amount: amt });
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update dispute");
    } finally {
      setSavingId(null);
    }
  }

  return (
    <div className="space-y-5">
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
          {error}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            Clause-Cited Landlord Dispute Packages
          </h3>
          <p className="text-xs text-slate-500">
            Generate formal audit exception notices ready to email your landlord or property manager
          </p>
        </div>
        <button
          onClick={handleGenerate}
          disabled={!statementId || generating}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-500 disabled:opacity-50"
        >
          <FileSignature className="h-4 w-4" />
          {generating ? "Generating..." : "Generate Dispute Letter"}
        </button>
      </div>

      {disputes.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <Send className="mx-auto mb-3 h-8 w-8 text-slate-400" />
          <p className="text-sm font-semibold text-slate-900">No Dispute Letters Generated Yet</p>
          <p className="mt-1 text-xs text-slate-500">
            Click &ldquo;Generate Dispute Letter&rdquo; above to export a formal PDF citing every violated lease clause.
          </p>
        </div>
      ) : (
        <div className="space-y-5">
          {disputes.map((d) => {
            const recoveredVal = recoveredInputs[d.id] ?? d.recovered_amount;
            return (
              <div
                key={d.id}
                className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs"
              >
                {/* Header & Recovery Controls */}
                <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 bg-slate-50/80 px-5 py-4">
                  <div>
                    <div className="flex items-center gap-2.5">
                      <span className="text-sm font-bold text-slate-900">
                        Dispute #{d.id} — Claimed: {formatMoney(d.total_claimed_overcharge)}
                      </span>
                      <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700 capitalize">
                        {d.status}
                      </span>
                    </div>
                    <p className="mt-0.5 text-xs text-slate-500">
                      Recovered so far:{" "}
                      <span className="font-semibold text-emerald-600">
                        {formatMoney(d.recovered_amount)}
                      </span>
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-white p-1">
                      {STATUS_STEPS.map((step) => (
                        <button
                          key={step}
                          onClick={() => handleStatusUpdate(d, step)}
                          disabled={savingId === d.id}
                          className={`rounded-md px-2.5 py-1 text-[11px] font-semibold capitalize transition ${
                            d.status === step
                              ? step === "credited"
                                ? "bg-emerald-600 text-white"
                                : "bg-slate-900 text-white"
                              : "text-slate-600 hover:bg-slate-100"
                          }`}
                        >
                          {step === "credited" && d.status === "credited" && (
                            <CheckCircle2 className="mr-1 inline h-3 w-3" />
                          )}
                          {step}
                        </button>
                      ))}
                    </div>

                    <div className="flex items-center gap-1.5">
                      <input
                        type="number"
                        step="0.01"
                        value={recoveredVal}
                        onChange={(e) =>
                          setRecoveredInputs((prev) => ({ ...prev, [d.id]: e.target.value }))
                        }
                        className="tabular-nums w-28 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-800 outline-none focus:border-emerald-500"
                        placeholder="Recovered $"
                      />
                      <button
                        onClick={() => handleStatusUpdate(d, d.status)}
                        disabled={savingId === d.id}
                        className="rounded-lg border border-emerald-300 bg-emerald-50 px-2.5 py-1.5 text-xs font-semibold text-emerald-700 hover:bg-emerald-100"
                      >
                        Save $
                      </button>
                    </div>

                    <a
                      href={api.getDisputePdfUrl(d.id)}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-800"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download PDF
                    </a>
                  </div>
                </div>

                {/* Letter Preview */}
                <div className="max-h-[460px] overflow-y-auto bg-slate-50/40 p-6">
                  <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-800">
                    {d.letter_markdown}
                  </pre>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
