import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatINR(amount: number): string {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(amount);
}

export function formatRelativeTime(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "";

  const now = Date.now();
  const diffSeconds = Math.max(0, Math.floor((now - date.getTime()) / 1000));

  if (diffSeconds < 60) return "Just now";
  const diffMinutes = Math.floor(diffSeconds / 60);
  if (diffMinutes < 60) return `${diffMinutes}m ago`;
  const diffHours = Math.floor(diffMinutes / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays < 7) return `${diffDays}d ago`;

  return date.toLocaleDateString("en-IN", {
    month: "short",
    day: "numeric",
  });
}

export function redactSensitiveText(text: string): string {
  return text.replace(/Bearer\s+[A-Za-z0-9\-._~+/]+=*/gi, "Bearer [redacted]");
}

const TOOL_LABELS: Record<string, { running: string; done: string }> = {
  search_restaurants: {
    running: "Searching restaurants...",
    done: "Searched restaurants",
  },
  get_menu: {
    running: "Checking menu & dietary tags...",
    done: "Checked menu",
  },
  add_to_cart: {
    running: "Updating your cart...",
    done: "Updated your cart",
  },
  view_cart: {
    running: "Reviewing your cart...",
    done: "Reviewed your cart",
  },
  preview_order: {
    running: "Preparing your order preview...",
    done: "Prepared order preview",
  },
  place_order: {
    running: "Placing your confirmed order...",
    done: "Placed your order",
  },
  track_order: {
    running: "Checking order status...",
    done: "Checked order status",
  },
  cancel_order: {
    running: "Cancelling order...",
    done: "Processed cancellation",
  },
};

export function friendlyToolLabel(
  toolName: string,
  status: "running" | "success" | "error",
): string {
  const entry = TOOL_LABELS[toolName];
  if (!entry) {
    return status === "running"
      ? `Running ${toolName.replaceAll("_", " ")}...`
      : `Finished ${toolName.replaceAll("_", " ")}`;
  }
  if (status === "running") return entry.running;
  if (status === "error") return `${entry.done} (needs attention)`;
  return entry.done;
}

export function formatDietaryLabel(pref: string): string {
  switch (pref) {
    case "veg":
      return "Vegetarian";
    case "jain":
      return "Jain";
    case "eggetarian":
      return "Eggetarian";
    case "nonveg":
      return "Non-Veg";
    default:
      return pref;
  }
}

export const DELIVERY_FEE_INR = 40;
export const FREE_DELIVERY_MIN_INR = 500;
export const HIGH_VALUE_THRESHOLD_INR = 2000;

export function estimateDeliveryFee(subtotal: number): number {
  if (subtotal <= 0) return 0;
  return subtotal >= FREE_DELIVERY_MIN_INR ? 0 : DELIVERY_FEE_INR;
}
