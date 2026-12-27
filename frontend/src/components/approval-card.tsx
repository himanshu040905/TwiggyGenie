"use client";

import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Receipt,
  ShieldCheck,
  Store,
  UtensilsCrossed,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { ApprovalPreview, CartResponse } from "@/lib/types";
import { formatINR } from "@/lib/utils";

interface ApprovalCardProps {
  preview: ApprovalPreview;
  cart: CartResponse | null;
  disabled: boolean;
  onApprove: (highValueConfirmed: boolean) => void;
  onRequestChanges: () => void;
}

const ITEM_TINTS = [
  "bg-[#eef2ff] text-[#3358d4]",
  "bg-[#fff8de] text-[#a16207]",
  "bg-[#ecfdf3] text-[#166534]",
  "bg-[#fff7ed] text-[#c2410c]",
];

export function ApprovalCard({
  preview,
  cart,
  disabled,
  onApprove,
  onRequestChanges,
}: ApprovalCardProps) {
  const [highValueChecked, setHighValueChecked] = useState(false);

  const isHighValue = preview.requires_additional_confirmation;
  const restaurantName =
    preview.restaurant_name || cart?.restaurant_name || "Selected restaurant";

  const items =
    preview.items && preview.items.length > 0
      ? preview.items
      : (cart?.items ?? []).map((item) => ({
          dish_id: item.dish_id,
          dish_name: item.dish_name,
          quantity: item.quantity,
          unit_price: item.unit_price_snapshot,
          line_total: item.line_subtotal,
        }));

  const expiryText = (() => {
    const dt = new Date(preview.expires_at);
    if (Number.isNaN(dt.getTime())) return null;
    return dt.toLocaleTimeString("en-IN", {
      hour: "2-digit",
      minute: "2-digit",
    });
  })();

  const approveDisabled = disabled || (isHighValue && !highValueChecked);

  return (
    <section
      aria-label="Order preview awaiting your approval"
      className={
        isHighValue
          ? "rounded-3xl border-2 border-[var(--sun-border)] bg-white p-5 sm:p-6 soft-card"
          : "rounded-3xl border-2 border-[var(--brand-soft-border)] bg-white p-5 sm:p-6 soft-card"
      }
    >
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div
            className={
              isHighValue
                ? "flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[var(--sun)] text-[var(--sun-ink)]"
                : "flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[var(--brand)] text-white"
            }
          >
            <Receipt className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-lg font-extrabold tracking-tight text-[var(--text-primary)]">
                Order Preview
              </h3>
              <Badge variant={isHighValue ? "sun" : "amber"}>
                Not placed yet
              </Badge>
            </div>
            <p className="mt-0.5 flex items-center gap-1.5 text-xs font-medium text-[var(--text-secondary)]">
              <Store className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{restaurantName}</span>
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs font-semibold text-[var(--text-secondary)]">
          <span className="inline-flex items-center gap-1 rounded-full bg-[var(--bg-muted)] px-2.5 py-1 tabular-nums">
            <Clock className="h-3.5 w-3.5" aria-hidden="true" />
            ~{preview.estimated_eta_minutes} min
          </span>
          {expiryText && (
            <span className="rounded-full bg-[var(--bg-muted)] px-2.5 py-1 tabular-nums">
              Valid until {expiryText}
            </span>
          )}
        </div>
      </div>

      {/* Itemized breakdown */}
      {items.length > 0 && (
        <ul className="mb-5 divide-y divide-[var(--border-subtle)] rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-cream)]/50 px-3.5">
          {items.map((item, idx) => (
            <li
              key={`${item.dish_id}-${item.dish_name}`}
              className="flex items-center justify-between gap-3 py-3 text-sm"
            >
              <div className="flex min-w-0 items-center gap-3">
                <div
                  className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${ITEM_TINTS[idx % ITEM_TINTS.length]}`}
                  aria-hidden="true"
                >
                  <UtensilsCrossed className="h-4 w-4" />
                </div>
                <div className="min-w-0">
                  <div className="truncate font-bold text-[var(--text-primary)]">
                    {item.dish_name}
                  </div>
                  <div className="text-xs font-medium text-[var(--text-muted)] tabular-nums">
                    {formatINR(item.unit_price)} × {item.quantity}
                  </div>
                </div>
              </div>
              <span className="shrink-0 text-sm font-extrabold text-[var(--text-primary)] tabular-nums">
                {formatINR(item.line_total)}
              </span>
            </li>
          ))}
        </ul>
      )}

      {/* Totals */}
      <dl className="mb-5 space-y-1.5 text-sm">
        <div className="flex justify-between text-[var(--text-secondary)]">
          <dt>Subtotal</dt>
          <dd className="font-semibold tabular-nums">{formatINR(preview.subtotal)}</dd>
        </div>
        <div className="flex justify-between text-[var(--text-secondary)]">
          <dt>Delivery fee</dt>
          <dd className="font-semibold tabular-nums">
            {preview.delivery_fee === 0 ? "Free" : formatINR(preview.delivery_fee)}
          </dd>
        </div>
        <div className="flex justify-between border-t border-[var(--border-subtle)] pt-2.5 text-base font-extrabold text-[var(--text-primary)]">
          <dt>Final total</dt>
          <dd className="tabular-nums">{formatINR(preview.total_amount)}</dd>
        </div>
      </dl>

      {/* High-value order (> ₹2,000) additional confirmation */}
      {isHighValue && (
        <div className="mb-5 rounded-2xl border border-[var(--sun-border)] bg-[var(--sun-soft)] p-3.5">
          <div className="mb-2 flex items-start gap-2 text-xs font-semibold text-[var(--sun-ink)]">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              {preview.additional_confirmation_reason ||
                `This order exceeds ₹2,000 (total ${formatINR(
                  preview.total_amount,
                )}). Additional explicit confirmation is required.`}
            </span>
          </div>
          <label className="flex cursor-pointer items-start gap-2 text-xs font-medium text-[var(--sun-ink)]">
            <input
              type="checkbox"
              checked={highValueChecked}
              onChange={(e) => setHighValueChecked(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-[var(--sun-border)] accent-[#18181b]"
            />
            <span>
              I confirm that I want to place this high-value order for{" "}
              <strong className="tabular-nums">
                {formatINR(preview.total_amount)}
              </strong>
              .
            </span>
          </label>
        </div>
      )}

      <div className="flex flex-col gap-2 sm:flex-row">
        <Button
          onClick={() => onApprove(isHighValue)}
          disabled={approveDisabled}
          variant={isHighValue ? "amber" : "default"}
          size="lg"
          className="flex-1"
        >
          <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
          Approve &amp; Place Order
        </Button>
        <Button
          onClick={onRequestChanges}
          disabled={disabled}
          variant="outline"
          size="lg"
          className="sm:w-auto"
        >
          Request Changes
        </Button>
      </div>

      <p className="mt-3.5 flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-muted)]">
        <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-[var(--brand)]" aria-hidden="true" />
        Approval sends a confirmation message to Genie; the backend verifies everything before placing the order.
      </p>
    </section>
  );
}
