"use client";
import { ACCEPTED_TYPES } from "@/lib/api";

/** Camera or library on phones; file picker on desktop. */
export function PhotoPicker({ label, onPick, disabled }: { label: string; onPick: (f: File) => void; disabled?: boolean }) {
  return (
    <label className={`flex min-h-40 cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-line bg-card p-6 text-center ${disabled ? "opacity-50" : ""}`}>
      <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
        <path d="M4 8h3l2-3h6l2 3h3v11H4z" /><circle cx="12" cy="13" r="4" />
      </svg>
      <span className="font-medium">{label}</span>
      <span className="text-xs text-muted">JPEG, PNG, WebP or HEIC, up to 10 MB</span>
      <input type="file" accept={ACCEPTED_TYPES.join(",")} capture="environment" className="sr-only" disabled={disabled}
             onChange={(e) => { const file = e.target.files?.[0]; if (file) onPick(file); e.target.value = ""; }} />
    </label>
  );
}

export function checkPhoto(file: File): string | null {
  if (!ACCEPTED_TYPES.includes(file.type)) return `That file type (${file.type || "unknown"}) isn't supported.`;
  if (file.size > 10 * 1024 * 1024) return "That photo is over 10 MB.";
  return null;
}
