import {
  AuthTokenResponse,
  CartResponse,
  ConversationDetail,
  ConversationSummary,
  RegisterPayload,
  UserProfile,
} from "@/lib/types";
import { redactSensitiveText } from "@/lib/utils";

const TOKEN_STORAGE_KEY = "twiggy_genie_jwt";

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(message: string, status: number, code?: string) {
    super(redactSensitiveText(message));
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function storeToken(token: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
}

export function clearStoredToken(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(TOKEN_STORAGE_KEY);
}

function extractErrorDetail(body: unknown, fallback: string): { message: string; code?: string } {
  if (!body || typeof body !== "object") {
    return { message: fallback };
  }
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === "string" && detail.trim()) {
    return { message: detail };
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { msg?: string; loc?: Array<string | number> };
    const field = first?.loc?.slice(-1)[0];
    if (first?.msg) {
      return { message: field ? `${field}: ${first.msg}` : first.msg };
    }
  }
  if (detail && typeof detail === "object") {
    const obj = detail as { message?: string; code?: string; reasons?: string[] };
    const reasons = Array.isArray(obj.reasons) && obj.reasons.length > 0
      ? ` ${obj.reasons.join(" ")}`
      : "";
    return {
      message: (obj.message || fallback) + reasons,
      code: obj.code,
    };
  }
  return { message: fallback };
}

async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const effectiveToken = token !== undefined ? token : getStoredToken();
  if (effectiveToken) {
    headers.set("Authorization", `Bearer ${effectiveToken}`);
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      "Unable to reach the Twiggy Genie server. Ensure the backend is running on port 8000.",
      0,
      "NETWORK_ERROR",
    );
  }

  let data: unknown = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await response.json().catch(() => null);
  }

  if (!response.ok) {
    const { message, code } = extractErrorDetail(
      data,
      `Request failed with status ${response.status}.`,
    );
    throw new ApiError(message, response.status, code);
  }

  return data as T;
}

export async function loginApi(
  email: string,
  password: string,
): Promise<AuthTokenResponse> {
  return apiRequest<AuthTokenResponse>(
    "/api/auth/login",
    {
      method: "POST",
      body: JSON.stringify({ email, password }),
    },
    null,
  );
}

export async function registerApi(
  payload: RegisterPayload,
): Promise<UserProfile> {
  return apiRequest<UserProfile>(
    "/api/auth/register",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    null,
  );
}

export async function fetchCurrentUser(token?: string | null): Promise<UserProfile> {
  return apiRequest<UserProfile>("/api/users/me", { method: "GET" }, token);
}

export async function fetchChatSessions(token?: string | null): Promise<ConversationSummary[]> {
  return apiRequest<ConversationSummary[]>("/api/chat/sessions", { method: "GET" }, token);
}

export async function fetchChatSessionDetail(
  conversationId: string,
  token?: string | null,
): Promise<ConversationDetail> {
  return apiRequest<ConversationDetail>(
    `/api/chat/sessions/${encodeURIComponent(conversationId)}`,
    { method: "GET" },
    token,
  );
}

export async function fetchCart(token?: string | null): Promise<CartResponse> {
  return apiRequest<CartResponse>("/api/cart", { method: "GET" }, token);
}

export async function updateCartItemQuantity(
  itemId: string,
  quantity: number,
  token?: string | null,
): Promise<CartResponse> {
  return apiRequest<CartResponse>(
    `/api/cart/items/${encodeURIComponent(itemId)}`,
    {
      method: "PATCH",
      body: JSON.stringify({ quantity }),
    },
    token,
  );
}

export async function removeCartItem(
  itemId: string,
  token?: string | null,
): Promise<CartResponse> {
  return apiRequest<CartResponse>(
    `/api/cart/items/${encodeURIComponent(itemId)}`,
    { method: "DELETE" },
    token,
  );
}
