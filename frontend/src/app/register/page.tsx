"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertCircle, Eye, EyeOff, Loader2 } from "lucide-react";
import { useAuth } from "@/components/auth-context";
import { BrandLogo } from "@/components/brand-logo";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api";
import type { DietaryPreference } from "@/lib/types";

const CITIES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Chennai",
  "Pune",
];

const DIETARY_OPTIONS: Array<{ value: DietaryPreference; label: string }> = [
  { value: "veg", label: "Vegetarian" },
  { value: "jain", label: "Jain" },
  { value: "eggetarian", label: "Eggetarian" },
  { value: "nonveg", label: "Non-Veg" },
];

const COMMON_ALLERGENS = [
  "peanut",
  "tree_nut",
  "dairy",
  "gluten",
  "shellfish",
  "egg",
  "soy",
];

export default function RegisterPage() {
  const router = useRouter();
  const { user, loading, register } = useAuth();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [fullName, setFullName] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [deliveryAddress, setDeliveryAddress] = useState("");
  const [dietaryPreference, setDietaryPreference] = useState<DietaryPreference>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [defaultBudget, setDefaultBudget] = useState("500");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!loading && user) {
      router.replace("/");
    }
  }, [loading, user, router]);

  function toggleAllergen(item: string) {
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((a) => a !== item) : [...prev, item],
    );
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    const parsedBudget = Number.parseInt(defaultBudget, 10);
    if (!Number.isFinite(parsedBudget) || parsedBudget < 1) {
      setError("Please enter a valid positive default budget in INR.");
      return;
    }

    setSubmitting(true);
    try {
      await register({
        email: email.trim(),
        password,
        full_name: fullName.trim() || null,
        city: city.trim(),
        delivery_address: deliveryAddress.trim() || null,
        dietary_preference: dietaryPreference,
        allergens,
        default_budget_inr: parsedBudget,
      });
      router.replace("/");
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to create your account right now.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="flex min-h-screen flex-col items-center justify-center px-4 py-10">
      <Card className="w-full max-w-lg overflow-hidden p-0">
        <div className="bg-[var(--brand)] px-7 py-6 text-white sm:px-8">
          <BrandLogo inverted />
          <h1 className="mt-5 text-2xl font-extrabold tracking-tight text-[var(--sun)]">
            Create your account
          </h1>
          <p className="mt-1 text-sm text-white/85">
            Set your dietary preferences and allergies once—Genie enforces them automatically.
          </p>
        </div>

        <div className="p-7 sm:p-8">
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
                htmlFor="register-email"
                className="block text-sm font-semibold text-[var(--text-primary)]"
              >
                Email address
              </label>
              <span
                id="register-email-hint"
                className="block text-xs text-[var(--text-muted)]"
              >
                Format: you@example.com
              </span>
              <Input
                id="register-email"
                name="email"
                type="email"
                autoComplete="username"
                spellCheck={false}
                enterKeyHint="next"
                required
                aria-describedby="register-email-hint"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
              <p className="field-error items-center gap-1.5 text-xs text-[var(--danger-text)]">
                <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                Enter a valid email address.
              </p>
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="register-password"
                className="block text-sm font-semibold text-[var(--text-primary)]"
              >
                Password
              </label>
              <span
                id="register-password-hint"
                className="block text-xs text-[var(--text-muted)]"
              >
                At least 8 characters.
              </span>
              <div className="relative">
                <Input
                  id="register-password"
                  name="new-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
                  enterKeyHint="next"
                  minLength={8}
                  maxLength={72}
                  required
                  aria-describedby="register-password-hint"
                  placeholder="Choose a strong password"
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
              <p className="field-error items-center gap-1.5 text-xs text-[var(--danger-text)]">
                <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                Password must be at least 8 characters.
              </p>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label
                  htmlFor="register-name"
                  className="block text-sm font-semibold text-[var(--text-primary)]"
                >
                  Full name <span className="font-normal text-[var(--text-muted)]">(optional)</span>
                </label>
                <Input
                  id="register-name"
                  name="full-name"
                  type="text"
                  autoComplete="name"
                  enterKeyHint="next"
                  placeholder="Priya Sharma"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                />
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="register-city"
                  className="block text-sm font-semibold text-[var(--text-primary)]"
                >
                  City
                </label>
                <select
                  id="register-city"
                  name="city"
                  required
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  className="flex h-11 w-full rounded-2xl border border-[var(--border-subtle)] bg-white px-3.5 text-sm text-[var(--text-primary)] focus-visible:border-[var(--brand)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--brand)]/20"
                >
                  {CITIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="register-address"
                className="block text-sm font-semibold text-[var(--text-primary)]"
              >
                Delivery address <span className="font-normal text-[var(--text-muted)]">(optional)</span>
              </label>
              <Input
                id="register-address"
                name="street-address"
                type="text"
                autoComplete="street-address"
                enterKeyHint="next"
                placeholder="House / street / landmark"
                value={deliveryAddress}
                onChange={(e) => setDeliveryAddress(e.target.value)}
              />
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label
                  htmlFor="register-diet"
                  className="block text-sm font-semibold text-[var(--text-primary)]"
                >
                  Dietary preference
                </label>
                <select
                  id="register-diet"
                  name="dietary_preference"
                  value={dietaryPreference}
                  onChange={(e) =>
                    setDietaryPreference(e.target.value as DietaryPreference)
                  }
                  className="flex h-11 w-full rounded-2xl border border-[var(--border-subtle)] bg-white px-3.5 text-sm text-[var(--text-primary)] focus-visible:border-[var(--brand)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--brand)]/20"
                >
                  {DIETARY_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="register-budget"
                  className="block text-sm font-semibold text-[var(--text-primary)]"
                >
                  Default budget (INR)
                </label>
                <Input
                  id="register-budget"
                  name="default_budget_inr"
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={100000}
                  required
                  enterKeyHint="done"
                  value={defaultBudget}
                  onChange={(e) => setDefaultBudget(e.target.value)}
                />
              </div>
            </div>

            <fieldset className="space-y-2">
              <legend className="text-sm font-semibold text-[var(--text-primary)]">
                Allergens to exclude{" "}
                <span className="font-normal text-[var(--text-muted)]">(optional)</span>
              </legend>
              <div className="flex flex-wrap gap-2">
                {COMMON_ALLERGENS.map((item) => {
                  const selected = allergens.includes(item);
                  return (
                    <button
                      key={item}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => toggleAllergen(item)}
                      className={`rounded-full border px-3.5 py-1.5 text-xs font-semibold capitalize transition-colors cursor-pointer ${
                        selected
                          ? "border-[var(--ink)] bg-[var(--ink)] text-white"
                          : "border-[var(--border-subtle)] bg-[var(--bg-cream)] text-[var(--text-secondary)] hover:border-[var(--sun-border)] hover:bg-[var(--sun-soft)] hover:text-[var(--sun-ink)]"
                      }`}
                    >
                      {item.replace("_", " ")}
                    </button>
                  );
                })}
              </div>
            </fieldset>

            <Button type="submit" size="lg" className="w-full" disabled={submitting}>
              {submitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  Creating account...
                </>
              ) : (
                "Create account"
              )}
            </Button>
          </form>

          <div className="mt-6 flex items-center justify-between border-t border-[var(--border-subtle)] pt-5 text-sm">
            <span className="text-[var(--text-secondary)]">Already have an account?</span>
            <Link
              href="/login"
              className="font-bold text-[var(--brand)] hover:underline"
            >
              Sign in
            </Link>
          </div>
        </div>
      </Card>
    </main>
  );
}
