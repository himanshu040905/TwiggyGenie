"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { Loader2 } from "lucide-react";
import { useAuth } from "@/components/auth-context";
import { ChatWorkspace } from "@/components/chat-workspace";

export default function HomePage() {
  const router = useRouter();
  const { user, loading } = useAuth();

  useEffect(() => {
    if (!loading && !user) {
      router.replace("/login");
    }
  }, [loading, user, router]);

  if (loading || !user) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[var(--bg-cream)]">
        <div className="flex items-center gap-2 text-sm text-[var(--text-secondary)]">
          <Loader2
            className="h-4 w-4 animate-spin text-[var(--brand)]"
            aria-hidden="true"
          />
          Loading Twiggy Genie...
        </div>
      </main>
    );
  }

  return <ChatWorkspace user={user} />;
}
