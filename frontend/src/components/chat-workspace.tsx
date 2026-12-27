"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  AlertCircle,
  ArrowUp,
  CheckCircle2,
  Flame,
  Loader2,
  MapPin,
  Menu,
  Salad,
  ShieldAlert,
  ShoppingBag,
  Soup,
  Sparkles,
  Utensils,
} from "lucide-react";
import { useAuth } from "@/components/auth-context";
import { ApprovalCard } from "@/components/approval-card";
import { BrandLogo } from "@/components/brand-logo";
import { CartSidebar } from "@/components/cart-sidebar";
import { LeftSidebar } from "@/components/left-sidebar";
import { MobileDrawer } from "@/components/mobile-drawer";
import { ToolActivityPanel } from "@/components/tool-activity-panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  ApiError,
  fetchCart,
  fetchChatSessionDetail,
  fetchChatSessions,
  removeCartItem,
  updateCartItemQuantity,
} from "@/lib/api";
import { streamChat } from "@/lib/sse";
import type {
  ApprovalPreview,
  CartResponse,
  ChatMessage,
  ConversationSummary,
  OrderPlacedEvent,
  ToolTraceEntry,
  UserProfile,
} from "@/lib/types";
import {
  formatDietaryLabel,
  formatINR,
  redactSensitiveText,
} from "@/lib/utils";

const SUGGESTED_PROMPTS = [
  "Find me a vegetarian dinner under ₹300.",
  "I want Jain food near me.",
  "Order chicken biryani for two.",
  "Find something without peanuts.",
];

export function ChatWorkspace({ user }: { user: UserProfile }) {
  const { token, logout } = useAuth();

  const [sessions, setSessions] = useState<ConversationSummary[]>([]);
  const [loadingSessions, setLoadingSessions] = useState(true);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loadingMessages, setLoadingMessages] = useState(false);

  const [cart, setCart] = useState<CartResponse | null>(null);
  const [loadingCart, setLoadingCart] = useState(true);
  const [mutatingCartItemId, setMutatingCartItemId] = useState<string | null>(null);
  const [cartError, setCartError] = useState<string | null>(null);

  const [composerText, setComposerText] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [streamingToolTrace, setStreamingToolTrace] = useState<ToolTraceEntry[]>([]);
  const [streamingText, setStreamingText] = useState("");
  const [pendingApproval, setPendingApproval] = useState<ApprovalPreview | null>(null);
  const [placedOrder, setPlacedOrder] = useState<OrderPlacedEvent | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");

  const [leftDrawerOpen, setLeftDrawerOpen] = useState(false);
  const [rightDrawerOpen, setRightDrawerOpen] = useState(false);

  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  const scrollToBottom = useCallback(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [messages, streamingText, streamingToolTrace, pendingApproval, placedOrder, scrollToBottom]);

  const handleAuthError = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) {
        logout("expired");
        return true;
      }
      return false;
    },
    [logout],
  );

  const loadSessions = useCallback(async () => {
    if (!token) return;
    setLoadingSessions(true);
    try {
      const list = await fetchChatSessions(token);
      setSessions(list);
    } catch (err) {
      if (!handleAuthError(err)) {
        setChatError(
          err instanceof ApiError
            ? err.message
            : "Could not load previous conversations.",
        );
      }
    } finally {
      setLoadingSessions(false);
    }
  }, [token, handleAuthError]);

  const loadCart = useCallback(async () => {
    if (!token) return;
    setLoadingCart(true);
    setCartError(null);
    try {
      const data = await fetchCart(token);
      setCart(data);
    } catch (err) {
      if (!handleAuthError(err)) {
        setCartError(
          err instanceof ApiError ? err.message : "Unable to load your cart.",
        );
      }
    } finally {
      setLoadingCart(false);
    }
  }, [token, handleAuthError]);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;

    fetchChatSessions(token)
      .then((list) => {
        if (!cancelled) setSessions(list);
      })
      .catch((err) => {
        if (!cancelled && !handleAuthError(err)) {
          setChatError(
            err instanceof ApiError
              ? err.message
              : "Could not load previous conversations.",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingSessions(false);
      });

    fetchCart(token)
      .then((data) => {
        if (!cancelled) setCart(data);
      })
      .catch((err) => {
        if (!cancelled && !handleAuthError(err)) {
          setCartError(
            err instanceof ApiError ? err.message : "Unable to load your cart.",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingCart(false);
      });

    return () => {
      cancelled = true;
    };
  }, [token, handleAuthError]);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
    };
  }, []);

  const handleNewChat = useCallback(() => {
    abortControllerRef.current?.abort();
    setIsStreaming(false);
    setActiveSessionId(null);
    setMessages([]);
    setStreamingToolTrace([]);
    setStreamingText("");
    setPendingApproval(null);
    setPlacedOrder(null);
    setChatError(null);
    setLeftDrawerOpen(false);
    composerRef.current?.focus();
  }, []);

  const handleSelectSession = useCallback(
    async (sessionId: string) => {
      if (!token) return;
      abortControllerRef.current?.abort();
      setIsStreaming(false);
      setChatError(null);
      setStreamingToolTrace([]);
      setStreamingText("");
      setPendingApproval(null);
      setPlacedOrder(null);
      setLoadingMessages(true);
      setLeftDrawerOpen(false);

      try {
        const detail = await fetchChatSessionDetail(sessionId, token);
        setActiveSessionId(detail.id);
        setMessages(detail.messages);
        await loadCart();
      } catch (err) {
        if (!handleAuthError(err)) {
          setChatError(
            err instanceof ApiError
              ? err.message
              : "Could not load this conversation.",
          );
        }
      } finally {
        setLoadingMessages(false);
      }
    },
    [token, handleAuthError, loadCart],
  );

  const sendMessage = useCallback(
    async (rawMessage: string) => {
      const message = rawMessage.trim();
      if (!message || !token || isStreaming) return;

      setChatError(null);
      setComposerText("");
      setIsStreaming(true);
      setStreamingToolTrace([]);
      setStreamingText("");
      setPlacedOrder(null);

      const userMessage: ChatMessage = {
        id: `local-user-${Date.now()}`,
        role: "user",
        content: message,
        tool_trace: [],
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, userMessage]);

      const controller = new AbortController();
      abortControllerRef.current = controller;

      let accumulatedReply = "";
      let traceEntries: ToolTraceEntry[] = [];
      let receivedApproval: ApprovalPreview | null = null;
      let receivedOrderPlaced: OrderPlacedEvent | null = null;
      let streamError: string | null = null;
      let finalConversationId = activeSessionId;
      let finalAwaitingApproval = false;

      try {
        await streamChat({
          token,
          message,
          conversationId: activeSessionId,
          signal: controller.signal,
          onEvent: (evt) => {
            const d = evt.data;

            if (evt.event === "tool_start") {
              const toolName = String(d.tool_name || "tool");
              const entry: ToolTraceEntry = {
                tool_name: toolName,
                input_summary:
                  d.input_summary && typeof d.input_summary === "object"
                    ? (d.input_summary as Record<string, unknown>)
                    : undefined,
                status: "running",
              };
              traceEntries = [...traceEntries, entry];
              setStreamingToolTrace(traceEntries);
              setAnnouncement(`Running ${toolName.replaceAll("_", " ")}`);
            } else if (evt.event === "tool_result") {
              const toolName = String(d.tool_name || "tool");
              const status = d.status === "error" ? "error" : "success";
              const resultSummary =
                typeof d.result_summary === "string"
                  ? redactSensitiveText(d.result_summary)
                  : undefined;

              // Update the latest matching running trace item, or append if unmatched.
              let updated = false;
              const nextTrace = [...traceEntries];
              for (let i = nextTrace.length - 1; i >= 0; i--) {
                if (
                  nextTrace[i].tool_name === toolName &&
                  nextTrace[i].status === "running"
                ) {
                  nextTrace[i] = {
                    ...nextTrace[i],
                    status,
                    result_summary: resultSummary,
                  };
                  updated = true;
                  break;
                }
              }
              if (!updated) {
                nextTrace.push({
                  tool_name: toolName,
                  status,
                  result_summary: resultSummary,
                });
              }
              traceEntries = nextTrace;
              setStreamingToolTrace(traceEntries);
            } else if (evt.event === "approval_required") {
              receivedApproval = {
                confirmation_id: String(d.confirmation_id || ""),
                expires_at: String(d.expires_at || ""),
                subtotal: Number(d.subtotal || 0),
                delivery_fee: Number(d.delivery_fee || 0),
                total_amount: Number(d.total_amount || 0),
                estimated_eta_minutes: Number(d.estimated_eta_minutes || 0),
                requires_additional_confirmation: Boolean(
                  d.requires_additional_confirmation,
                ),
                additional_confirmation_reason:
                  typeof d.additional_confirmation_reason === "string"
                    ? d.additional_confirmation_reason
                    : null,
              };
              setPendingApproval(receivedApproval);
              setAnnouncement(
                "Order preview ready. Explicit approval is required before placing the order.",
              );
            } else if (evt.event === "order_placed") {
              receivedOrderPlaced = {
                order_id: String(d.order_id || ""),
                status: String(d.status || "PLACED"),
                total_amount: Number(d.total_amount || 0),
                restaurant_name:
                  typeof d.restaurant_name === "string"
                    ? d.restaurant_name
                    : undefined,
              };
              setPlacedOrder(receivedOrderPlaced);
              setPendingApproval(null);
              setAnnouncement(
                `Order placed successfully. Status: ${receivedOrderPlaced.status}.`,
              );
            } else if (evt.event === "clarification") {
              setAnnouncement("Genie asked a clarifying question.");
            } else if (evt.event === "token") {
              // Supports both single-chunk and incremental multi-chunk token events.
              const chunk = typeof d.content === "string" ? d.content : "";
              if (chunk) {
                accumulatedReply += chunk;
                setStreamingText(accumulatedReply);
              }
            } else if (evt.event === "error") {
              streamError =
                typeof d.message === "string"
                  ? redactSensitiveText(d.message)
                  : "Something went wrong while processing your request.";
              setChatError(streamError);
            } else if (evt.event === "done") {
              if (typeof d.conversation_id === "string" && d.conversation_id) {
                finalConversationId = d.conversation_id;
                setActiveSessionId(d.conversation_id);
              }
              finalAwaitingApproval = Boolean(d.awaiting_user_approval);
              if (!finalAwaitingApproval && !receivedApproval) {
                setPendingApproval(null);
              }
            }
          },
        });

        if (accumulatedReply || traceEntries.length > 0) {
          const assistantMessage: ChatMessage = {
            id: `local-assistant-${Date.now()}`,
            role: "assistant",
            content:
              accumulatedReply ||
              (streamError
                ? "I couldn't complete that request. Please see the error above."
                : "Done."),
            tool_trace: traceEntries,
            created_at: new Date().toISOString(),
          };
          setMessages((prev) => [...prev, assistantMessage]);
        }

        if (finalConversationId) {
          await loadSessions();
        }
        await loadCart();
      } catch (err) {
        if ((err as Error)?.name === "AbortError") {
          return;
        }
        if (!handleAuthError(err)) {
          const msg =
            err instanceof ApiError
              ? err.message
              : "Failed to communicate with Genie. Please try again.";
          setChatError(msg);
        }
      } finally {
        setIsStreaming(false);
        setStreamingText("");
        setStreamingToolTrace([]);
        abortControllerRef.current = null;
      }
    },
    [token, isStreaming, activeSessionId, handleAuthError, loadSessions, loadCart],
  );

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void sendMessage(composerText);
  }

  async function handleUpdateCartQuantity(itemId: string, quantity: number) {
    if (!token) return;
    setMutatingCartItemId(itemId);
    setCartError(null);
    try {
      const updated = await updateCartItemQuantity(itemId, quantity, token);
      setCart(updated);
      // Any direct cart change invalidates an existing preview in the UI too.
      setPendingApproval(null);
    } catch (err) {
      if (!handleAuthError(err)) {
        setCartError(
          err instanceof ApiError ? err.message : "Could not update quantity.",
        );
      }
    } finally {
      setMutatingCartItemId(null);
    }
  }

  async function handleRemoveCartItem(itemId: string) {
    if (!token) return;
    setMutatingCartItemId(itemId);
    setCartError(null);
    try {
      const updated = await removeCartItem(itemId, token);
      setCart(updated);
      setPendingApproval(null);
    } catch (err) {
      if (!handleAuthError(err)) {
        setCartError(
          err instanceof ApiError ? err.message : "Could not remove item.",
        );
      }
    } finally {
      setMutatingCartItemId(null);
    }
  }

  function handleApproveOrder(highValueConfirmed: boolean) {
    // Always sends approval as a normal message to /api/chat (never calls /api/orders/place).
    const approvalMessage = highValueConfirmed
      ? "Yes, I explicitly confirm and approve placing this high-value order above ₹2,000."
      : "Yes, I approve placing this order.";
    void sendMessage(approvalMessage);
  }

  function handleRequestChanges() {
    setComposerText("I'd like to make a change to my order before placing it: ");
    composerRef.current?.focus();
  }

  const showWelcome = messages.length === 0 && !isStreaming && !loadingMessages;
  const isPlantDiet =
    user.dietary_preference === "veg" || user.dietary_preference === "jain";

  return (
    <div className="flex h-[100svh] w-full overflow-hidden bg-[var(--bg-cream)]">
      {/* Screen-reader polite announcer for streaming updates */}
      <div className="visually-hidden" aria-live="polite">
        {announcement}
      </div>

      {/* Desktop Left Sidebar */}
      <div className="hidden w-72 shrink-0 border-r border-[var(--border-subtle)] lg:block">
        <LeftSidebar
          user={user}
          sessions={sessions}
          activeSessionId={activeSessionId}
          loadingSessions={loadingSessions}
          onNewChat={handleNewChat}
          onSelectSession={(id) => void handleSelectSession(id)}
          onLogout={() => logout("manual")}
        />
      </div>

      {/* Main Chat Area */}
      <main className="flex min-w-0 flex-1 flex-col">
        {/* Top bar with crisp pill profile chips */}
        <header className="flex h-16 shrink-0 items-center justify-between gap-3 border-b border-[var(--border-subtle)] bg-white/90 px-4 backdrop-blur-xs">
          <div className="flex min-w-0 items-center gap-2.5">
            <Button
              variant="ghost"
              size="icon"
              className="lg:hidden"
              onClick={() => setLeftDrawerOpen(true)}
              aria-label="Open menu"
              aria-expanded={leftDrawerOpen}
            >
              <Menu className="h-5 w-5" aria-hidden="true" />
            </Button>
            <div className="lg:hidden">
              <BrandLogo compact />
            </div>
            <div className="min-w-0">
              <h1 className="truncate text-base font-extrabold tracking-tight text-[var(--text-primary)]">
                {activeSessionId
                  ? sessions.find((s) => s.id === activeSessionId)?.title ||
                    "Genie Conversation"
                  : "Twiggy Genie"}
              </h1>
              <div className="mt-0.5 flex flex-wrap items-center gap-1.5 sm:hidden">
                <span className="truncate text-[11px] font-medium text-[var(--text-muted)]">
                  {formatDietaryLabel(user.dietary_preference)} • {user.city}
                </span>
              </div>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <div className="hidden items-center gap-1.5 sm:flex">
              <Badge
                variant={isPlantDiet ? "safe" : "default"}
                className="px-2.5 py-1 text-[11px]"
              >
                <Utensils className="h-3 w-3" aria-hidden="true" />
                {formatDietaryLabel(user.dietary_preference)}
              </Badge>
              <Badge variant="neutral" className="px-2.5 py-1 text-[11px]">
                <MapPin className="h-3 w-3" aria-hidden="true" />
                {user.city}
              </Badge>
              {user.allergens.length > 0 && (
                <Badge
                  variant="amber"
                  className="hidden px-2.5 py-1 text-[11px] capitalize md:inline-flex"
                >
                  <ShieldAlert className="h-3 w-3" aria-hidden="true" />
                  No {user.allergens.map((a) => a.replace("_", " ")).join(", ")}
                </Badge>
              )}
            </div>

            <Button
              variant="outline"
              size="sm"
              className="xl:hidden"
              onClick={() => setRightDrawerOpen(true)}
              aria-label="Open cart"
              aria-expanded={rightDrawerOpen}
            >
              <ShoppingBag className="h-4 w-4 text-[var(--brand)]" aria-hidden="true" />
              <span className="hidden sm:inline">Cart</span>
              {cart && cart.item_count > 0 && (
                <Badge variant="ink" className="px-1.5 py-0 text-[10px] tabular-nums">
                  {cart.item_count}
                </Badge>
              )}
            </Button>
          </div>
        </header>

        {/* Scrollable chat feed */}
        <div className="genie-scroll flex-1 overflow-y-auto px-4 py-6">
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-5">
            {chatError && (
              <div
                role="alert"
                className="flex items-start gap-2.5 rounded-2xl border border-[var(--danger-border)] bg-[var(--danger-bg)] px-4 py-3 text-sm font-medium text-[var(--danger-text)]"
              >
                <AlertCircle
                  className="mt-0.5 h-4 w-4 shrink-0"
                  aria-hidden="true"
                />
                <span>{chatError}</span>
              </div>
            )}

            {loadingMessages && (
              <div className="flex items-center justify-center gap-2 py-12 text-sm font-medium text-[var(--text-muted)]">
                <Loader2 className="h-4 w-4 animate-spin text-[var(--brand)]" aria-hidden="true" />
                Loading conversation...
              </div>
            )}

            {showWelcome && (
              <section className="flex flex-col gap-5 py-4 sm:py-8">
                {/* Editorial cobalt + marigold hero card */}
                <div className="relative overflow-hidden rounded-3xl bg-[var(--brand)] px-6 py-7 text-white soft-card sm:px-8 sm:py-9">
                  <div className="flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
                    <div className="max-w-lg">
                      <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--bg-cream)] px-3 py-1 text-[11px] font-bold uppercase tracking-wider text-[var(--ink)]">
                        <Sparkles className="h-3.5 w-3.5 text-[var(--brand)]" aria-hidden="true" />
                        Your AI Food Assistant
                      </span>
                      <h2 className="mt-4 text-3xl font-extrabold leading-[1.08] tracking-tight text-[var(--sun)] sm:text-4xl">
                        What are you craving
                        {user.full_name ? `, ${user.full_name.split(" ")[0]}` : ""}?
                      </h2>
                      <p className="mt-3 max-w-md text-sm leading-relaxed text-white/90">
                        Tell me your cravings, budget, spice preference, or delivery time. I respect your{" "}
                        <strong className="font-bold text-white">
                          {formatDietaryLabel(user.dietary_preference)}
                        </strong>{" "}
                        profile and never place an order without your approval.
                      </p>
                    </div>

                    <div
                      className="flex shrink-0 items-center gap-2.5 self-start sm:self-end"
                      aria-hidden="true"
                    >
                      <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[var(--sun)] text-[var(--sun-ink)] shadow-sm">
                        <Flame className="h-6 w-6" strokeWidth={2.2} />
                      </div>
                      <div className="flex h-12 w-12 items-center justify-center rounded-full bg-[var(--bg-cream)] text-[#166534] shadow-sm">
                        <Salad className="h-6 w-6" strokeWidth={2.2} />
                      </div>
                      <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-white/18 text-white ring-1 ring-white/25">
                        <Soup className="h-6 w-6" strokeWidth={2.2} />
                      </div>
                    </div>
                  </div>
                </div>

                {/* Suggested prompt pills */}
                <div className="space-y-2.5">
                  <div className="px-1 text-[11px] font-bold uppercase tracking-wider text-[var(--text-muted)]">
                    Try asking
                  </div>
                  <div className="grid w-full grid-cols-1 gap-2.5 sm:grid-cols-2">
                    {SUGGESTED_PROMPTS.map((prompt) => (
                      <button
                        key={prompt}
                        type="button"
                        onClick={() => void sendMessage(prompt)}
                        className="group flex items-center justify-between gap-3 rounded-2xl border border-[var(--border-subtle)] bg-white px-4 py-3.5 text-left text-sm font-semibold text-[var(--text-primary)] soft-card transition-all duration-150 hover:border-[var(--sun-border)] hover:bg-[var(--sun-soft)] cursor-pointer"
                      >
                        <span>{prompt}</span>
                        <span
                          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[var(--bg-muted)] text-[var(--text-primary)] transition-colors group-hover:bg-[var(--ink)] group-hover:text-white"
                          aria-hidden="true"
                        >
                          <ArrowUp className="h-3.5 w-3.5 rotate-45" />
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              </section>
            )}

            {!loadingMessages &&
              messages.map((msg) => {
                const isUser = msg.role === "user";
                return (
                  <article
                    key={msg.id}
                    className={`flex flex-col ${
                      isUser ? "items-end" : "items-start"
                    }`}
                  >
                    <div
                      className={
                        isUser
                          ? "max-w-[85%] rounded-3xl rounded-tr-md bg-[var(--ink)] px-4.5 py-3 text-sm leading-relaxed text-white shadow-xs sm:max-w-[75%]"
                          : "w-full max-w-[92%] sm:max-w-[85%]"
                      }
                    >
                      {isUser ? (
                        <p className="whitespace-pre-wrap">{msg.content}</p>
                      ) : (
                        <>
                          <ToolActivityPanel entries={msg.tool_trace} />
                          <div className="rounded-3xl rounded-tl-md border border-[var(--border-subtle)] bg-white px-4.5 py-3.5 text-sm leading-relaxed text-[var(--text-primary)] soft-card">
                            <p className="whitespace-pre-wrap">{msg.content}</p>
                          </div>
                        </>
                      )}
                    </div>
                  </article>
                );
              })}

            {isStreaming && (
              <article className="flex flex-col items-start">
                <div className="w-full max-w-[92%] sm:max-w-[85%]">
                  <ToolActivityPanel entries={streamingToolTrace} active />
                  <div className="rounded-3xl rounded-tl-md border border-[var(--border-subtle)] bg-white px-4.5 py-3.5 text-sm leading-relaxed text-[var(--text-primary)] soft-card">
                    {streamingText ? (
                      <p className="whitespace-pre-wrap">{streamingText}</p>
                    ) : (
                      <div className="flex items-center gap-2 font-medium text-[var(--text-muted)]">
                        <Loader2
                          className="h-3.5 w-3.5 animate-spin text-[var(--brand)]"
                          aria-hidden="true"
                        />
                        <span>Genie is thinking...</span>
                      </div>
                    )}
                  </div>
                </div>
              </article>
            )}

            {pendingApproval && !isStreaming && (
              <ApprovalCard
                preview={pendingApproval}
                cart={cart}
                disabled={isStreaming}
                onApprove={handleApproveOrder}
                onRequestChanges={handleRequestChanges}
              />
            )}

            {placedOrder && (
              <section
                role="status"
                className="flex items-start gap-3 rounded-3xl border border-[var(--safe-border)] bg-[var(--safe-bg)] p-4.5 text-sm text-[var(--safe-text)] soft-card"
              >
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl bg-white text-[var(--safe-text)] shadow-xs">
                  <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
                </div>
                <div>
                  <h3 className="font-extrabold">Order Placed Successfully</h3>
                  <p className="mt-0.5 text-xs font-medium text-[var(--safe-text)]/90">
                    {placedOrder.restaurant_name
                      ? `${placedOrder.restaurant_name} • `
                      : ""}
                    Total {formatINR(placedOrder.total_amount)} • Status:{" "}
                    <strong>{placedOrder.status}</strong>
                  </p>
                  <p className="mt-1 font-mono text-[11px] text-[var(--safe-text)]/80">
                    Order ID: {placedOrder.order_id}
                  </p>
                </div>
              </section>
            )}

            <div ref={messagesEndRef} />
          </div>
        </div>

        {/* Composer */}
        <footer className="shrink-0 border-t border-[var(--border-subtle)] bg-white/95 px-4 py-3 backdrop-blur-xs">
          <form
            onSubmit={handleSubmit}
            className="mx-auto flex w-full max-w-3xl items-end gap-2 rounded-3xl border border-[var(--border-subtle)] bg-[var(--bg-cream)] p-2 transition-shadow focus-within:border-[var(--brand)] focus-within:ring-2 focus-within:ring-[var(--brand)]/20"
          >
            <label htmlFor="chat-composer" className="visually-hidden">
              Message Twiggy Genie
            </label>
            <textarea
              id="chat-composer"
              ref={composerRef}
              rows={1}
              value={composerText}
              onChange={(e) => setComposerText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void sendMessage(composerText);
                }
              }}
              placeholder="Ask Genie for restaurants, menus, cart edits, or order status..."
              className="max-h-32 min-h-[40px] flex-1 resize-none bg-transparent px-3 py-2 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
            />
            <Button
              type="submit"
              size="icon"
              disabled={!composerText.trim() || isStreaming}
              aria-label="Send message"
              className="h-10 w-10 shrink-0 rounded-full"
            >
              {isStreaming ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <ArrowUp className="h-4 w-4" strokeWidth={2.5} aria-hidden="true" />
              )}
            </Button>
          </form>
          <p className="mx-auto mt-1.5 max-w-3xl text-center text-[11px] font-medium text-[var(--text-muted)]">
            Genie always previews totals and asks for explicit approval before placing any order.
          </p>
        </footer>
      </main>

      {/* Desktop Right Cart Sidebar */}
      <div className="hidden w-80 shrink-0 border-l border-[var(--border-subtle)] xl:block">
        <CartSidebar
          cart={cart}
          loading={loadingCart}
          mutatingItemId={mutatingCartItemId}
          error={cartError}
          onRefresh={() => void loadCart()}
          onUpdateQuantity={(id, qty) => void handleUpdateCartQuantity(id, qty)}
          onRemoveItem={(id) => void handleRemoveCartItem(id)}
        />
      </div>

      {/* Mobile Left Drawer */}
      <MobileDrawer
        open={leftDrawerOpen}
        onClose={() => setLeftDrawerOpen(false)}
        side="left"
        label="Twiggy Genie menu"
      >
        <LeftSidebar
          user={user}
          sessions={sessions}
          activeSessionId={activeSessionId}
          loadingSessions={loadingSessions}
          onNewChat={handleNewChat}
          onSelectSession={(id) => void handleSelectSession(id)}
          onLogout={() => logout("manual")}
          showBrandHeader={false}
        />
      </MobileDrawer>

      {/* Mobile / Tablet Right Cart Drawer */}
      <MobileDrawer
        open={rightDrawerOpen}
        onClose={() => setRightDrawerOpen(false)}
        side="right"
        label="Your Cart"
      >
        <CartSidebar
          cart={cart}
          loading={loadingCart}
          mutatingItemId={mutatingCartItemId}
          error={cartError}
          onRefresh={() => void loadCart()}
          onUpdateQuantity={(id, qty) => void handleUpdateCartQuantity(id, qty)}
          onRemoveItem={(id) => void handleRemoveCartItem(id)}
          showHeader={false}
        />
      </MobileDrawer>
    </div>
  );
}
