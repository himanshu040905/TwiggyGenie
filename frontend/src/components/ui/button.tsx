import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-full text-sm font-semibold transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--brand)]/40 focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 cursor-pointer active:scale-[0.98]",
  {
    variants: {
      variant: {
        default:
          "bg-[var(--ink)] text-white shadow-xs hover:bg-[var(--ink-hover)]",
        brand:
          "bg-[var(--brand)] text-white shadow-xs hover:bg-[var(--brand-hover)]",
        sun:
          "bg-[var(--sun)] text-[var(--sun-ink)] shadow-xs hover:bg-[var(--sun-hover)]",
        secondary:
          "bg-[var(--bg-muted)] text-[var(--text-primary)] hover:bg-[#e5dfd2]",
        outline:
          "border border-[var(--border-subtle)] bg-white text-[var(--text-primary)] hover:bg-[var(--bg-muted)]",
        ghost:
          "text-[var(--text-secondary)] hover:bg-[var(--bg-muted)] hover:text-[var(--text-primary)]",
        destructive:
          "bg-[#dc2626] text-white hover:bg-[#b91c1c]",
        amber:
          "bg-[var(--sun)] text-[var(--sun-ink)] border border-[var(--sun-border)] hover:bg-[var(--sun-hover)]",
      },
      size: {
        default: "h-10 px-4 py-2",
        sm: "h-8 px-3 text-xs",
        lg: "h-11 px-6 text-sm",
        icon: "h-9 w-9",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, ...props }, ref) => (
    <button
      ref={ref}
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    />
  ),
);
Button.displayName = "Button";
