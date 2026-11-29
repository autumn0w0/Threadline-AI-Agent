"use client";
import { SWATCH } from "@/lib/taxonomy";

export function Title({ children, sub }: { children: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <header className="mb-4">
      <h1 className="text-2xl font-semibold tracking-tight">{children}</h1>
      {sub && <p className="mt-1 text-sm text-muted">{sub}</p>}
    </header>
  );
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { kind?: "primary" | "ghost" | "danger"; busy?: boolean };
export function Button({ kind = "primary", busy, className = "", children, disabled, ...rest }: BtnProps) {
  const look = {
    primary: "bg-accent text-accent-ink",
    ghost: "border border-line bg-card text-ink",
    danger: "border border-danger text-danger bg-card",
  }[kind];
  return (
    <button {...rest} disabled={disabled || busy}
            className={`min-h-11 rounded-xl px-4 text-sm font-medium transition active:scale-[.98] disabled:opacity-50 ${look} ${className}`}>
      {busy ? "Working…" : children}
    </button>
  );
}

export function Card({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return <section className={`rounded-2xl border border-line bg-card p-4 ${className}`}>{children}</section>;
}

export function ErrorBox({ error }: { error: string | null }) {
  if (!error) return null;
  return <p role="alert" className="my-3 rounded-xl border border-danger/40 bg-danger/10 p-3 text-sm text-danger">{error}</p>;
}

export function Field({ label, hint, children }: { label: string; hint?: React.ReactNode; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 flex items-center gap-2 text-sm font-medium">{label}{hint}</span>
      {children}
    </label>
  );
}

export const inputCls = "w-full min-h-11 rounded-xl border border-line bg-card px-3 text-ink outline-none focus:border-accent";

export function Swatch({ color, size = 14 }: { color: string; size?: number }) {
  return <span aria-hidden="true" className="inline-block shrink-0 rounded-full border border-line"
               style={{ width: size, height: size, background: SWATCH[color] || "#ccc" }} />;
}

/** Multi-select chips (colours, seasons, styles). */
export function Chips({ options, value, onChange, swatches, label }: {
  options: string[]; value: string[]; onChange: (v: string[]) => void; swatches?: boolean; label: string;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1.5">
      {options.map((o) => {
        const on = value.includes(o);
        return (
          <button type="button" key={o} aria-pressed={on}
                  onClick={() => onChange(on ? value.filter((v) => v !== o) : [...value, o])}
                  className={`flex min-h-9 items-center gap-1.5 rounded-full border px-3 text-sm ${on ? "border-accent bg-soft font-medium" : "border-line"}`}>
            {swatches && <Swatch color={o} />}{o}
          </button>
        );
      })}
    </div>
  );
}

/** "Low confidence" marker next to an AI-suggested field (FR-02: uncertain attributes are labelled). */
export function Unsure() {
  return <span className="rounded-full bg-yellow-200 px-2 text-[11px] font-medium text-yellow-900">check this</span>;
}

export function Photo({ src, alt, className = "" }: { src: string | null; alt: string; className?: string }) {
  return src
    // eslint-disable-next-line @next/next/no-img-element
    ? <img src={src} alt={alt} className={`object-cover ${className}`} loading="lazy" />
    : <div className={`flex items-center justify-center bg-soft text-xs text-muted ${className}`}>no photo</div>;
}
