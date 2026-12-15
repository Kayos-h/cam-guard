"use client";

import { useState } from "react";
import { CheckCircle2, Download, FileSignature, Send } from "lucide-react";
import type { Dispute } from "@/lib/types";
import { api, formatMoney } from "@/lib/api";

interface DisputePanelProps {
  statementId: number | null;
  disputes: Dispute[];
  onRefresh: () => Promise<void>;
  readOnly?: boolean;
}

const STATUS_STEPS: Dispute["status"][] = ["drafted", "sent", "negotiating", "credited"];

export function DisputePanel({ statementId, disputes, onRefresh, readOnly }: DisputePanelProps) {
  const [generating, setGenerating] = useState(false);
  const [savingId, setSavingId] = useState<number | null>(null);
  const [recoveredInputs, setRecoveredInputs] = useState<Record<number, string>>({});
  const [noteInputs, setNoteInputs] = useState<Record<number, string>>({});
  const [emailInputs, setEmailInputs] = useState<Record<number, string>>({});
  const [savingNoteId, setSavingNoteId] = useState<number | null>(null);
  const [sendingId, setSendingId] = useState<number | null>(null);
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

  async function handleSendEmail(dispute: Dispute) {
    const toEmail = (emailInputs[dispute.id] || "").trim();
    if (!toEmail) return;
    setSendingId(dispute.id);
    setError(null);
    try {
      await api.sendDisputeEmail(dispute.id, toEmail);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send letter");
    } finally {
      setSendingId(null);
    }
  }

  async function handleAddNote(dispute: Dispute) {
    const message = (noteInputs[dispute.id] || "").trim();
    if (!message) return;
    setSavingNoteId(dispute.id);
    setError(null);
    try {
      await api.addDisputeNote(dispute.id, message);
      setNoteInputs((prev) => ({ ...prev, [dispute.id]: "" }));
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add note");
    } finally {
      setSavingNoteId(null);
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

      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            Clause-Cited Landlord Dispute Packages
          </h3>
          <p className="text-xs text-slate-500">
            Generate formal audit exception notices ready to email your landlord or property manager
          </p>
        </div>
        {!readOnly && (
          <button
            onClick={handleGenerate}
            disabled={!statementId || generating}
            className="inline-flex items-center gap-2 rounded-lg bg-strong px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-strong-hover disabled:opacity-50"
          >
            <FileSignature className="h-4 w-4" />
            {generating ? "Generating..." : "Generate Dispute Letter"}
          </button>
        )}
      </div>

      {disputes.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-surface p-10 text-center">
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
                className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-xs"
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
                    {!readOnly && (
                    <>
                    <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-surface p-1">
                      {STATUS_STEPS.map((step) => (
                        <button
                          key={step}
                          onClick={() => handleStatusUpdate(d, step)}
                          disabled={savingId === d.id}
                          className={`rounded-md px-2.5 py-1 text-[11px] font-semibold capitalize transition ${
                            d.status === step
                              ? step === "credited"
                                ? "bg-emerald-600 text-white dark:bg-emerald-500 dark:text-slate-950"
                                : "bg-strong text-white"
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
                        className="tabular-nums w-28 rounded-lg border border-slate-200 bg-surface px-2.5 py-1.5 font-mono text-xs text-slate-800 outline-none focus:border-emerald-500"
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
                    </>
                    )}

                    <button
                      onClick={() => {
                        api.downloadDisputePdf(d.id).catch((err) =>
                          setError(err instanceof Error ? err.message : "Download failed")
                        );
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-strong px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-strong-hover"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download PDF
                    </button>

                    <div className="flex items-center gap-1.5">
                      <input
                        type="email"
                        value={emailInputs[d.id] || ""}
                        onChange={(e) =>
                          setEmailInputs((prev) => ({ ...prev, [d.id]: e.target.value }))
                        }
                        placeholder="landlord@email.com"
                        className="w-40 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                      />
                      <button
                        onClick={() => handleSendEmail(d)}
                        disabled={sendingId === d.id || !(emailInputs[d.id] || "").trim()}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
                      >
                        <Send className="h-3.5 w-3.5" />
                        {sendingId === d.id ? "Sending..." : "Email"}
                      </button>
                    </div>
                  </div>
                </div>

                {/* Letter Preview */}
                <div className="max-h-[460px] overflow-y-auto bg-slate-50/40 p-6">
                  <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-800">
                    {d.letter_markdown}
                  </pre>
                </div>

                {/* Activity Timeline */}
                <div className="border-t border-slate-200 px-5 py-4">
                  <h4 className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                    Activity Timeline
                  </h4>
                  <ul className="mt-2 space-y-2">
                    {(d.events || []).length === 0 ? (
                      <li className="text-[11px] text-slate-400">No activity recorded yet.</li>
                    ) : (
                      d.events.map((event) => (
                        <li key={event.id} className="flex items-start gap-2 text-[11px]">
                          <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-indigo-500" />
                          <div>
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600 uppercase">
                              {event.event_type}
                            </span>
                            <span className="ml-2 text-slate-700">{event.message}</span>
                            <div className="text-[10px] text-slate-400">
                              {new Date(event.created_at).toLocaleString()}
                            </div>
                          </div>
                        </li>
                      ))
                    )}
                  </ul>
                  {!readOnly && (
                  <div className="mt-3 flex gap-2">
                    <input
                      value={noteInputs[d.id] || ""}
                      onChange={(e) =>
                        setNoteInputs((prev) => ({ ...prev, [d.id]: e.target.value }))
                      }
                      placeholder="Add a call/email/settlement note..."
                      className="min-w-0 flex-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                    <button
                      onClick={() => handleAddNote(d)}
                      disabled={savingNoteId === d.id || !(noteInputs[d.id] || "").trim()}
                      className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
                    >
                      {savingNoteId === d.id ? "Saving..." : "Add Note"}
                    </button>
                  </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
