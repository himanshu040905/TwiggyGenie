"use client";

import {
  LogOut,
  MapPin,
  MessageSquare,
  Plus,
  ShieldAlert,
  Utensils,
} from "lucide-react";
import { BrandLogo } from "@/components/brand-logo";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { ConversationSummary, UserProfile } from "@/lib/types";
import { cn, formatDietaryLabel, formatRelativeTime } from "@/lib/utils";

interface LeftSidebarProps {
  user: UserProfile;
  sessions: ConversationSummary[];
  activeSessionId: string | null;
  loadingSessions: boolean;
  onNewChat: () => void;
  onSelectSession: (id: string) => void;
  onLogout: () => void;
  showBrandHeader?: boolean;
}

export function LeftSidebar({
  user,
  sessions,
  activeSessionId,
  loadingSessions,
  onNewChat,
  onSelectSession,
  onLogout,
  showBrandHeader = true,
}: LeftSidebarProps) {
  const displayName = user.full_name || user.email.split("@")[0];
  const initials = displayName
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() || "")
    .join("");
  const isPlantDiet =
    user.dietary_preference === "veg" || user.dietary_preference === "jain";

  return (
    <aside className="flex h-full flex-col bg-white">
      {showBrandHeader && (
        <div className="px-4 pb-3 pt-5">
          <BrandLogo />
        </div>
      )}

      <div className="px-3 pb-3 pt-2">
        <Button
          onClick={onNewChat}
          className="h-10 w-full justify-center gap-2"
          variant="default"
        >
          <Plus className="h-4 w-4" strokeWidth={2.5} aria-hidden="true" />
          New Chat
        </Button>
      </div>

      <div className="flex min-h-0 flex-1 flex-col px-3 pt-1">
        <div className="mb-2 px-2 text-[11px] font-bold uppercase tracking-wider text-[var(--text-muted)]">
          Conversations
        </div>

        <nav
          aria-label="Previous conversations"
          className="genie-scroll flex-1 space-y-1.5 overflow-y-auto pb-3"
        >
          {loadingSessions ? (
            <div className="space-y-2 px-1">
              {[0, 1, 2].map((idx) => (
                <div
                  key={idx}
                  className="h-14 animate-pulse rounded-2xl bg-[var(--bg-muted)]"
                />
              ))}
            </div>
          ) : sessions.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-cream)]/70 px-3 py-6 text-center">
              <div className="mx-auto mb-2 flex h-9 w-9 items-center justify-center rounded-full bg-white text-[var(--brand)] shadow-xs">
                <MessageSquare className="h-4 w-4" aria-hidden="true" />
              </div>
              <p className="text-xs font-semibold text-[var(--text-primary)]">
                No conversations yet
              </p>
              <p className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                Start a chat to order safely.
              </p>
            </div>
          ) : (
            sessions.map((session) => {
              const isActive = session.id === activeSessionId;
              return (
                <button
                  key={session.id}
                  type="button"
                  onClick={() => onSelectSession(session.id)}
                  className={cn(
                    "flex w-full flex-col gap-1 rounded-2xl border px-3.5 py-2.5 text-left transition-all duration-150 cursor-pointer",
                    isActive
                      ? "border-[var(--sun-border)] bg-[var(--sun)] text-[var(--sun-ink)] shadow-[0_4px_12px_-6px_rgba(24,24,27,0.18)]"
                      : "border-transparent bg-transparent hover:bg-[var(--bg-cream)]",
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={cn(
                        "truncate text-sm",
                        isActive
                          ? "font-bold text-[var(--sun-ink)]"
                          : "font-semibold text-[var(--text-primary)]",
                      )}
                    >
                      {session.title}
                    </span>
                    {session.awaiting_user_approval && (
                      <Badge
                        variant={isActive ? "ink" : "sun"}
                        className="shrink-0 px-2 py-0 text-[10px]"
                      >
                        Approval
                      </Badge>
                    )}
                  </div>
                  <div
                    className={cn(
                      "flex items-center justify-between text-[11px] font-medium",
                      isActive ? "text-[var(--sun-ink)]/75" : "text-[var(--text-muted)]",
                    )}
                  >
                    <span>{formatRelativeTime(session.updated_at)}</span>
                    {session.order_id && (
                      <span
                        className={cn(
                          "font-bold",
                          isActive ? "text-[var(--sun-ink)]" : "text-[var(--safe-text)]",
                        )}
                      >
                        Ordered
                      </span>
                    )}
                  </div>
                </button>
              );
            })
          )}
        </nav>
      </div>

      {/* User profile & logout */}
      <div className="border-t border-[var(--border-subtle)] bg-[var(--bg-cream)]/60 p-3">
        <div className="mb-2.5 rounded-2xl border border-[var(--border-subtle)] bg-white p-3 soft-card">
          <div className="flex items-center gap-2.5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[var(--brand)] text-xs font-extrabold text-white">
              {initials || "U"}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-bold text-[var(--text-primary)]">
                {displayName}
              </div>
              <div className="truncate text-[11px] text-[var(--text-muted)]">
                {user.email}
              </div>
            </div>
          </div>

          <div className="mt-3 flex flex-wrap gap-1.5">
            <Badge
              variant={isPlantDiet ? "safe" : "default"}
              className="px-2 py-0.5 text-[10px]"
            >
              <Utensils className="h-3 w-3" aria-hidden="true" />
              {formatDietaryLabel(user.dietary_preference)}
            </Badge>
            <Badge variant="neutral" className="px-2 py-0.5 text-[10px]">
              <MapPin className="h-3 w-3" aria-hidden="true" />
              {user.city}
            </Badge>
            {user.allergens.length > 0 && (
              <Badge variant="amber" className="px-2 py-0.5 text-[10px] capitalize">
                <ShieldAlert className="h-3 w-3" aria-hidden="true" />
                No {user.allergens.map((a) => a.replace("_", " ")).join(", ")}
              </Badge>
            )}
          </div>
        </div>

        <Button
          variant="outline"
          size="sm"
          onClick={onLogout}
          className="h-9 w-full justify-center gap-1.5 text-[var(--text-secondary)]"
        >
          <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
          Sign out
        </Button>
      </div>
    </aside>
  );
}
