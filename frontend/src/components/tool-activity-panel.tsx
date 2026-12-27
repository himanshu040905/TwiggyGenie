"use client";

import { AlertCircle, CheckCircle2, Loader2 } from "lucide-react";
import type { ToolTraceEntry } from "@/lib/types";
import { friendlyToolLabel, redactSensitiveText } from "@/lib/utils";

interface ToolActivityPanelProps {
  entries: ToolTraceEntry[];
  active?: boolean;
}

export function ToolActivityPanel({
  entries,
  active = false,
}: ToolActivityPanelProps) {
  if (entries.length === 0) return null;

  return (
    <div
      className="mb-2.5 flex flex-wrap gap-1.5"
      aria-label="Genie activity"
    >
      {entries.map((entry, idx) => {
        const isError = entry.status === "error";
        const isRunning = entry.status === "running";
        const summary = entry.result_summary
          ? redactSensitiveText(entry.result_summary)
          : null;

        return (
          <div
            key={`${entry.tool_name}-${idx}`}
            className={
              isError
                ? "inline-flex max-w-full flex-col gap-0.5 rounded-2xl border border-[var(--danger-border)] bg-[var(--danger-bg)] px-3 py-1.5 text-xs"
                : isRunning || active
                  ? "inline-flex max-w-full flex-col gap-0.5 rounded-2xl border border-[var(--brand-soft-border)] bg-[var(--brand-soft)] px-3 py-1.5 text-xs"
                  : "inline-flex max-w-full flex-col gap-0.5 rounded-2xl border border-[var(--border-subtle)] bg-white px-3 py-1.5 text-xs shadow-[0_1px_2px_rgba(24,24,27,0.03)]"
            }
          >
            <div className="flex items-center gap-1.5">
              {isRunning && (
                <Loader2
                  className="h-3.5 w-3.5 shrink-0 animate-spin text-[var(--brand)]"
                  aria-hidden="true"
                />
              )}
              {entry.status === "success" && (
                <CheckCircle2
                  className="h-3.5 w-3.5 shrink-0 text-[var(--safe-text)]"
                  aria-hidden="true"
                />
              )}
              {isError && (
                <AlertCircle
                  className="h-3.5 w-3.5 shrink-0 text-[var(--danger-text)]"
                  aria-hidden="true"
                />
              )}
              <span
                className={
                  isError
                    ? "font-semibold text-[var(--danger-text)]"
                    : "font-semibold text-[var(--text-primary)]"
                }
              >
                {friendlyToolLabel(entry.tool_name, entry.status)}
              </span>
            </div>
            {summary && (
              <p className="pl-5 text-[11px] leading-snug text-[var(--text-secondary)]">
                {summary}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}
