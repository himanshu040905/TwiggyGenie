"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { X } from "lucide-react";

interface MobileDrawerProps {
  open: boolean;
  onClose: () => void;
  side: "left" | "right";
  label: string;
  children: ReactNode;
}

export function MobileDrawer({
  open,
  onClose,
  side,
  label,
  children,
}: MobileDrawerProps) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const sheetRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    const handleCancel = (event: Event) => {
      event.preventDefault();
      onClose();
    };
    const handleClick = (event: MouseEvent) => {
      if (sheetRef.current && !sheetRef.current.contains(event.target as Node)) {
        onClose();
      }
    };

    dialog.addEventListener("cancel", handleCancel);
    dialog.addEventListener("click", handleClick);
    return () => {
      dialog.removeEventListener("cancel", handleCancel);
      dialog.removeEventListener("click", handleClick);
    };
  }, [onClose]);

  return (
    <dialog
      ref={dialogRef}
      aria-label={label}
      className="genie-drawer"
    >
      <div
        className={`flex h-full w-full ${
          side === "right" ? "justify-end" : "justify-start"
        }`}
      >
        <div
          ref={sheetRef}
          className={`flex h-full w-[min(22rem,88dvw)] flex-col bg-white shadow-2xl ${
            side === "right"
              ? "rounded-l-3xl border-l border-[var(--border-subtle)]"
              : "rounded-r-3xl border-r border-[var(--border-subtle)]"
          }`}
        >
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] bg-[var(--bg-cream)]/60 px-4 py-3.5">
            <span className="text-sm font-extrabold tracking-tight text-[var(--text-primary)]">
              {label}
            </span>
            <button
              type="button"
              onClick={onClose}
              autoFocus
              aria-label={`Close ${label}`}
              className="rounded-full p-1.5 text-[var(--text-secondary)] hover:bg-[var(--bg-muted)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            {children}
          </div>
        </div>
      </div>
    </dialog>
  );
}
