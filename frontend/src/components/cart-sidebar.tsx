"use client";

import {
  Coffee,
  Cookie,
  Flame,
  Loader2,
  Minus,
  Pizza,
  Plus,
  RefreshCw,
  Salad,
  ShoppingBag,
  Soup,
  Store,
  Trash2,
  UtensilsCrossed,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { CartResponse } from "@/lib/types";
import {
  estimateDeliveryFee,
  formatINR,
  FREE_DELIVERY_MIN_INR,
} from "@/lib/utils";

interface CartSidebarProps {
  cart: CartResponse | null;
  loading: boolean;
  mutatingItemId: string | null;
  error: string | null;
  onRefresh: () => void;
  onUpdateQuantity: (itemId: string, quantity: number) => void;
  onRemoveItem: (itemId: string) => void;
  showHeader?: boolean;
}

function getDishTile(name: string, vegType: string) {
  const lower = name.toLowerCase();
  if (lower.includes("chai") || lower.includes("coffee") || lower.includes("lassi") || lower.includes("shake") || lower.includes("juice")) {
    return { Icon: Coffee, bg: "bg-[#eef2ff]", fg: "text-[#3358d4]" };
  }
  if (lower.includes("cake") || lower.includes("cookie") || lower.includes("gulab") || lower.includes("brownie") || lower.includes("dessert") || lower.includes("halwa")) {
    return { Icon: Cookie, bg: "bg-[#fff1f2]", fg: "text-[#be123c]" };
  }
  if (lower.includes("pizza") || lower.includes("naan") || lower.includes("roti") || lower.includes("paratha")) {
    return { Icon: Pizza, bg: "bg-[#fff8de]", fg: "text-[#a16207]" };
  }
  if (lower.includes("soup") || lower.includes("dal") || lower.includes("curry") || lower.includes("rasam") || lower.includes("sambar") || lower.includes("noodle")) {
    return { Icon: Soup, bg: "bg-[#fff7ed]", fg: "text-[#c2410c]" };
  }
  if (lower.includes("salad") || vegType === "veg") {
    return { Icon: Salad, bg: "bg-[#ecfdf3]", fg: "text-[#166534]" };
  }
  if (lower.includes("biryani") || lower.includes("tikka") || lower.includes("tandoori") || lower.includes("chili") || lower.includes("chilli")) {
    return { Icon: Flame, bg: "bg-[#fff7ed]", fg: "text-[#c2410c]" };
  }
  return { Icon: UtensilsCrossed, bg: "bg-[#f4f1ea]", fg: "text-[#52525b]" };
}

export function CartSidebar({
  cart,
  loading,
  mutatingItemId,
  error,
  onRefresh,
  onUpdateQuantity,
  onRemoveItem,
  showHeader = true,
}: CartSidebarProps) {
  const items = cart?.items ?? [];
  const subtotal = cart?.subtotal ?? 0;
  const deliveryFee = estimateDeliveryFee(subtotal);
  const estimatedTotal = subtotal + deliveryFee;
  const remainingForFree = Math.max(0, FREE_DELIVERY_MIN_INR - subtotal);
  const progressPct = Math.min(100, Math.round((subtotal / FREE_DELIVERY_MIN_INR) * 100));

  return (
    <aside className="flex h-full flex-col bg-white">
      {showHeader && (
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-4 py-4">
          <div className="flex items-center gap-2.5">
            <h2 className="text-lg font-extrabold tracking-tight text-[var(--text-primary)]">
              Your Cart
            </h2>
            {cart && cart.item_count > 0 && (
              <Badge variant="ink" className="px-2 py-0.5 text-[11px] tabular-nums">
                {cart.item_count}
              </Badge>
            )}
          </div>
          <Button
            variant="ghost"
            size="icon"
            onClick={onRefresh}
            disabled={loading}
            aria-label="Refresh cart"
            title="Refresh cart"
          >
            <RefreshCw
              className={`h-4 w-4 ${loading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
          </Button>
        </div>
      )}

      {!showHeader && (
        <div className="flex items-center justify-end border-b border-[var(--border-subtle)] px-4 py-2">
          <Button
            variant="ghost"
            size="sm"
            onClick={onRefresh}
            disabled={loading}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            Refresh cart
          </Button>
        </div>
      )}

      <div className="genie-scroll flex-1 overflow-y-auto p-4">
        {error && (
          <div
            role="alert"
            className="mb-3 rounded-2xl border border-[var(--danger-border)] bg-[var(--danger-bg)] px-3.5 py-2.5 text-xs font-medium text-[var(--danger-text)]"
          >
            {error}
          </div>
        )}

        {loading && !cart ? (
          <div className="space-y-3">
            {[0, 1].map((idx) => (
              <div
                key={idx}
                className="h-20 animate-pulse rounded-2xl bg-[var(--bg-muted)]"
              />
            ))}
          </div>
        ) : items.length === 0 ? (
          <div className="flex h-full min-h-[240px] flex-col items-center justify-center rounded-3xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-cream)]/70 px-5 py-8 text-center">
            <div className="mb-3.5 flex h-12 w-12 items-center justify-center rounded-2xl bg-[var(--sun)] text-[var(--sun-ink)] shadow-xs">
              <ShoppingBag className="h-5 w-5" strokeWidth={2.2} aria-hidden="true" />
            </div>
            <p className="text-sm font-bold text-[var(--text-primary)]">
              Your cart is empty
            </p>
            <p className="mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">
              Ask Genie to search restaurants or add dishes that fit your diet and allergies.
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            {cart?.restaurant_name && (
              <div className="flex items-center gap-2.5 rounded-2xl border border-[var(--brand-soft-border)] bg-[var(--brand-soft)] px-3.5 py-2.5">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[var(--brand)] text-white">
                  <Store className="h-4 w-4" aria-hidden="true" />
                </div>
                <div className="min-w-0">
                  <div className="truncate text-xs font-bold text-[var(--brand)]">
                    {cart.restaurant_name}
                  </div>
                  <div className="text-[11px] font-medium text-[var(--brand)]/75">
                    Single-restaurant cart
                  </div>
                </div>
              </div>
            )}

            <ul className="divide-y divide-[var(--border-subtle)]">
              {items.map((item) => {
                const isMutating = mutatingItemId === item.id;
                const { Icon, bg, fg } = getDishTile(item.dish_name, item.veg_type);
                return (
                  <li key={item.id} className="py-3.5 first:pt-1">
                    <div className="flex items-start gap-3">
                      <div
                        className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl ${bg} ${fg}`}
                        aria-hidden="true"
                      >
                        <Icon className="h-5 w-5" strokeWidth={2} />
                      </div>

                      <div className="min-w-0 flex-1">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="text-sm font-bold leading-snug text-[var(--text-primary)]">
                              {item.dish_name}
                            </div>
                            <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] font-medium text-[var(--text-muted)]">
                              <span className="capitalize">{item.veg_type}</span>
                              {item.jain_friendly && (
                                <span className="rounded-full bg-[var(--safe-bg)] px-1.5 py-0.5 text-[10px] font-semibold text-[var(--safe-text)]">
                                  Jain
                                </span>
                              )}
                            </div>
                          </div>
                          <span className="shrink-0 text-sm font-extrabold text-[var(--text-primary)] tabular-nums">
                            {formatINR(item.line_subtotal)}
                          </span>
                        </div>

                        <div className="mt-2.5 flex items-center justify-between gap-2">
                          <span className="text-[11px] font-medium text-[var(--text-muted)] tabular-nums">
                            {formatINR(item.unit_price_snapshot)} × {item.quantity}
                          </span>

                          <div className="flex items-center gap-1.5">
                            <div className="inline-flex items-center rounded-full border border-[var(--border-subtle)] bg-[var(--bg-cream)]/60 p-0.5">
                              <button
                                type="button"
                                onClick={() =>
                                  item.quantity > 1
                                    ? onUpdateQuantity(item.id, item.quantity - 1)
                                    : onRemoveItem(item.id)
                                }
                                disabled={isMutating}
                                aria-label={`Decrease quantity of ${item.dish_name}`}
                                className="flex h-6 w-6 items-center justify-center rounded-full text-[var(--text-secondary)] hover:bg-white disabled:opacity-40 cursor-pointer"
                              >
                                <Minus className="h-3 w-3" aria-hidden="true" />
                              </button>
                              <span className="flex h-6 min-w-6 items-center justify-center text-xs font-bold text-[var(--text-primary)] tabular-nums">
                                {isMutating ? (
                                  <Loader2
                                    className="h-3 w-3 animate-spin"
                                    aria-hidden="true"
                                  />
                                ) : (
                                  item.quantity
                                )}
                              </span>
                              <button
                                type="button"
                                onClick={() =>
                                  onUpdateQuantity(item.id, item.quantity + 1)
                                }
                                disabled={isMutating}
                                aria-label={`Increase quantity of ${item.dish_name}`}
                                className="flex h-6 w-6 items-center justify-center rounded-full text-[var(--text-secondary)] hover:bg-white disabled:opacity-40 cursor-pointer"
                              >
                                <Plus className="h-3 w-3" aria-hidden="true" />
                              </button>
                            </div>

                            <button
                              type="button"
                              onClick={() => onRemoveItem(item.id)}
                              disabled={isMutating}
                              aria-label={`Remove ${item.dish_name}`}
                              className="rounded-full p-1.5 text-[var(--text-muted)] hover:bg-[var(--danger-bg)] hover:text-[var(--danger-text)] disabled:opacity-40 cursor-pointer"
                            >
                              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                            </button>
                          </div>
                        </div>
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>

            {remainingForFree > 0 ? (
              <div className="rounded-2xl border border-[var(--sun-border)] bg-[var(--sun-soft)] px-3.5 py-2.5">
                <p className="text-[11px] font-semibold text-[var(--sun-ink)]">
                  Add <strong className="tabular-nums">{formatINR(remainingForFree)}</strong> more for free delivery
                </p>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-white/90">
                  <div
                    className="h-full rounded-full bg-[var(--sun)] transition-all duration-300"
                    style={{ width: `${progressPct}%` }}
                  />
                </div>
              </div>
            ) : (
              <div className="rounded-2xl border border-[var(--safe-border)] bg-[var(--safe-bg)] px-3.5 py-2 text-[11px] font-semibold text-[var(--safe-text)]">
                Free delivery unlocked on this order
              </div>
            )}
          </div>
        )}
      </div>

      {items.length > 0 && (
        <div className="border-t border-[var(--border-subtle)] bg-[var(--bg-cream)]/70 p-4">
          <dl className="space-y-1.5 text-sm">
            <div className="flex justify-between text-[var(--text-secondary)]">
              <dt>Subtotal</dt>
              <dd className="font-semibold tabular-nums">{formatINR(subtotal)}</dd>
            </div>
            <div className="flex justify-between text-[var(--text-secondary)]">
              <dt>Est. delivery fee</dt>
              <dd className="font-semibold tabular-nums">
                {deliveryFee === 0 ? "Free" : formatINR(deliveryFee)}
              </dd>
            </div>
            <div className="flex justify-between border-t border-[var(--border-subtle)] pt-2.5 text-base font-extrabold text-[var(--text-primary)]">
              <dt>Estimated total</dt>
              <dd className="tabular-nums">{formatINR(estimatedTotal)}</dd>
            </div>
          </dl>
          <p className="mt-2.5 text-[11px] leading-snug text-[var(--text-muted)]">
            Final total is confirmed during Genie&apos;s order preview before you approve placement.
          </p>
        </div>
      )}
    </aside>
  );
}
