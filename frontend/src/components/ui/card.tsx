import * as React from "react";
import { cn } from "@/lib/utils";

export function Card({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "soft-card rounded-3xl border border-[var(--border-subtle)] bg-white",
        className,
      )}
      {...props}
    />
  );
}
