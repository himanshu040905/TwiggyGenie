import { Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";

export function BrandLogo({
  compact = false,
  inverted = false,
  className,
}: {
  compact?: boolean;
  inverted?: boolean;
  className?: string;
}) {
  return (
    <div className={cn("flex items-center gap-2.5", className)}>
      <div
        className={cn(
          "flex h-10 w-10 shrink-0 items-center justify-center rounded-full shadow-xs",
          inverted
            ? "bg-[var(--sun)] text-[var(--sun-ink)]"
            : "bg-[var(--brand)] text-white",
        )}
        aria-hidden="true"
      >
        <Sparkles className="h-5 w-5" strokeWidth={2.2} />
      </div>
      {!compact && (
        <div className="min-w-0 leading-tight">
          <div
            className={cn(
              "truncate text-[15px] font-extrabold tracking-tight",
              inverted ? "text-white" : "text-[var(--text-primary)]",
            )}
          >
            Twiggy Genie
          </div>
          <div
            className={cn(
              "truncate text-[11px] font-semibold uppercase tracking-wider",
              inverted ? "text-white/75" : "text-[var(--brand)]",
            )}
          >
            AI Food Order
          </div>
        </div>
      )}
    </div>
  );
}
