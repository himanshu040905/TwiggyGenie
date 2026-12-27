import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold",
  {
    variants: {
      variant: {
        default:
          "border-[var(--brand-soft-border)] bg-[var(--brand-soft)] text-[var(--brand)]",
        safe:
          "border-[var(--safe-border)] bg-[var(--safe-bg)] text-[var(--safe-text)]",
        sun:
          "border-[var(--sun-border)] bg-[var(--sun)] text-[var(--sun-ink)]",
        ink:
          "border-[var(--ink)] bg-[var(--ink)] text-white",
        neutral:
          "border-[var(--border-subtle)] bg-[var(--bg-muted)] text-[var(--text-secondary)]",
        amber:
          "border-[var(--amber-border)] bg-[var(--amber-bg)] text-[var(--amber-text)]",
        danger:
          "border-[var(--danger-border)] bg-[var(--danger-bg)] text-[var(--danger-text)]",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return (
    <span className={cn(badgeVariants({ variant }), className)} {...props} />
  );
}
