"use client";

import { Suspense, useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertCircle, Eye, EyeOff, Loader2, ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/auth-context";
import { BrandLogo } from "@/components/brand-logo";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api";

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user, loading, login } = useAuth();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const sessionExpired = searchParams.get("expired") === "1";

  useEffect(() => {
    if (!loading && user) {
      router.replace("/");
    }
  }, [loading, user, router]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email.trim(), password);
      router.replace("/");
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to sign in. Please check your credentials.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card className="w-full max-w-md overflow-hidden p-0">
      <div className="bg-[var(--brand)] px-7 py-6 text-white sm:px-8">
        <BrandLogo inverted />
        <h1 className="mt-5 text-2xl font-extrabold tracking-tight text-[var(--sun)]">
          Welcome back
        </h1>
        <p className="mt-1 text-sm text-white/85">
          Sign in to access your dietary profile, active cart, and saved conversations.
        </p>
      </div>

      <div className="p-7 sm:p-8">
        {sessionExpired && !error && (
          <div
            role="status"
            className="mb-4 flex items-start gap-2.5 rounded-2xl border border-[var(--amber-border)] bg-[var(--amber-bg)] px-3.5 py-2.5 text-sm font-medium text-[var(--amber-text)]"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>Your session expired. Please sign in again to continue.</span>
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="mb-4 flex items-start gap-2.5 rounded-2xl border border-[var(--danger-border)] bg-[var(--danger-bg)] px-3.5 py-2.5 text-sm font-medium text-[var(--danger-text)]"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <label
              htmlFor="login-email"
              className="block text-sm font-semibold text-[var(--text-primary)]"
            >
              Email address
            </label>
            <span
              id="login-email-hint"
              className="block text-xs text-[var(--text-muted)]"
            >
              Format: you@example.com
            </span>
            <Input
              id="login-email"
              name="email"
              type="email"
              autoComplete="username"
              spellCheck={false}
              enterKeyHint="next"
              required
              aria-describedby="login-email-hint"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            <p className="field-error items-center gap-1.5 text-xs text-[var(--danger-text)]">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              Enter an email address in the format you@example.com.
            </p>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="login-password"
              className="block text-sm font-semibold text-[var(--text-primary)]"
            >
              Password
            </label>
            <div className="relative">
              <Input
                id="login-password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                enterKeyHint="done"
                required
                placeholder="Enter your password"
                className="pr-11"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              <button
                type="button"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-full p-1.5 text-[var(--text-muted)] hover:bg-[var(--bg-muted)] hover:text-[var(--text-primary)] cursor-pointer"
              >
                {showPassword ? (
                  <EyeOff className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Eye className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
            </div>
          </div>

          <Button type="submit" size="lg" className="w-full" disabled={submitting}>
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                Signing in...
              </>
            ) : (
              "Sign in"
            )}
          </Button>
        </form>

        <div className="mt-6 flex items-center justify-between border-t border-[var(--border-subtle)] pt-5 text-sm">
          <span className="text-[var(--text-secondary)]">New to Twiggy Genie?</span>
          <Link
            href="/register"
            className="font-bold text-[var(--brand)] hover:underline"
          >
            Create account
          </Link>
        </div>

        <div className="mt-4 flex items-center gap-2 rounded-2xl border border-[var(--safe-border)] bg-[var(--safe-bg)] px-3.5 py-2.5 text-xs font-medium text-[var(--safe-text)]">
          <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            Orders always require your explicit preview approval before placement.
          </span>
        </div>
      </div>
    </Card>
  );
}

export default function LoginPage() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center px-4 py-10">
      <Suspense fallback={<div className="text-sm text-[var(--text-muted)]">Loading...</div>}>
        <LoginForm />
      </Suspense>
    </main>
  );
}
