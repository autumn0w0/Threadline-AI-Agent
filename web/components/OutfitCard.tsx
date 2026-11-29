"use client";
// One ranked outfit: pieces, why it works, swap options and feedback buttons (FR-06, FR-07).
import { useEffect, useState } from "react";
import { outfits, type FeedbackAction, type Outfit } from "@/lib/api";
import { Photo } from "./ui";

const ACTIONS: { action: FeedbackAction; label: string; done: string }[] = [
  { action: "like", label: "👍 Like", done: "Liked" },
  { action: "dislike", label: "👎 Not for me", done: "Noted" },
  { action: "save", label: "Save", done: "Saved" },
  { action: "wear", label: "Wearing it", done: "Marked as worn" },
];

export function OutfitCard({ outfit, resultId, explained }: {
  outfit: Outfit; resultId: string; explained?: { summary: string; reasons: string[] };
}) {
  const summary = explained?.summary || outfit.summary;
  const reasons = explained?.reasons.length ? explained.reasons : outfit.reasons;
  const [sent, setSent] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [showWhy, setShowWhy] = useState(outfit.rank === 1);
  useEffect(() => { if (explained) setShowWhy(true); }, [explained]);   // open once the stylist's reasons arrive
  const open = showWhy;

  async function send(key: string, done: string, body: Parameters<typeof outfits.feedback>[1]) {
    setError(null);
    try {
      await outfits.feedback(resultId, body);
      setSent((s) => ({ ...s, [key]: done }));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <article className="rounded-2xl border border-line bg-card p-4">
      <div className="mb-3 flex items-baseline justify-between gap-2">
        <h3 className="font-semibold">Look {outfit.rank}</h3>
        <span className="text-xs text-muted">match {Math.round(outfit.score * 100)}%</span>
      </div>
      <ul className="grid grid-cols-3 gap-2">
        {outfit.items.map((it) => (
          <li key={it.item_id} className="text-xs">
            <Photo src={it.image_url} alt={it.name || it.type} className="aspect-square w-full rounded-xl" />
            <p className="mt-1 truncate font-medium">{it.name || it.type}</p>
            <p className="text-muted">{it.slot}{!it.owned && " · the piece you found"}</p>
          </li>
        ))}
      </ul>
      {outfit.missing_slots.length > 0 && (
        <p className="mt-2 text-xs text-muted">Nothing in your closet for: {outfit.missing_slots.join(", ")}.</p>
      )}
      {summary && <p className="mt-3 text-sm">{summary}</p>}
      {reasons.length > 0 && (
        <div className="mt-2">
          <button type="button" className="text-sm text-accent" aria-expanded={open} onClick={() => setShowWhy(!open)}>
            {open ? "Hide details" : "Details"}
          </button>
          {open && <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-muted">{reasons.map((r, i) => <li key={`${i}:${r}`}>{r}</li>)}</ul>}
        </div>
      )}
      {outfit.swaps.length > 0 && (
        <div className="mt-3">
          <p className="mb-1 text-xs font-medium text-muted">Swap a piece</p>
          <ul className="flex gap-2 overflow-x-auto pb-1">
            {outfit.swaps.map((s) => {
              const key = `swap:${s.slot}:${s.item.item_id}`;
              return (
                <li key={key} className="w-20 shrink-0 text-xs">
                  <button type="button" disabled={!!sent[key]} className="w-full text-left"
                          onClick={() => send(key, "Swapped", { outfit_id: outfit.outfit_id, action: "swap", slot: s.slot, item_id: s.item.item_id })}>
                    <Photo src={s.item.image_url} alt={s.item.name || s.item.type} className="aspect-square w-full rounded-lg" />
                    <span className="mt-0.5 block truncate">{sent[key] || `${s.slot}: ${s.item.name || s.item.type}`}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        {ACTIONS.map(({ action, label, done }) => (
          <button key={action} type="button" disabled={!!sent[action]}
                  onClick={() => send(action, done, { outfit_id: outfit.outfit_id, action })}
                  className={`min-h-9 rounded-full border px-3 text-sm ${sent[action] ? "border-accent bg-soft text-accent" : "border-line"}`}>
            {sent[action] || label}
          </button>
        ))}
      </div>
      {error && <p role="alert" className="mt-2 text-sm text-danger">{error}</p>}
    </article>
  );
}

export function RecommendationView({ rec }: { rec: { outfits: Outfit[]; result_id: string; note: string | null; reason_source: string } }) {
  // Reasons are short templates by default; "Why these outfits?" asks the stylist once for all of them.
  const [explained, setExplained] = useState<Record<string, { summary: string; reasons: string[] }> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const canExplain = rec.outfits.length > 0 && rec.reason_source !== "llm" && !explained;

  async function explain() {
    setBusy(true); setError(null);
    try {
      const out = await outfits.explain(rec.result_id);
      setExplained(Object.fromEntries(out.outfits.map((o) => [o.outfit_id, { summary: o.summary, reasons: o.reasons }])));
      if (out.reason_source !== "llm") setError("The stylist is unavailable right now, so these are the short reasons.");
    } catch (e) {
      setError(`${(e as Error).message} Showing the short reasons.`);   // template reasons stay on the cards
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      {rec.note && <p className="rounded-xl bg-soft p-3 text-sm">{rec.note}</p>}
      {rec.outfits.length === 0 && <p className="text-sm text-muted">No outfit fits this request yet. Try adding more items to your closet.</p>}
      {canExplain && (
        <button type="button" disabled={busy} onClick={explain}
                className="min-h-9 rounded-full border border-accent px-3 text-sm text-accent disabled:opacity-50">
          {busy
            ? <span className="flex items-center gap-2"><span aria-hidden="true" className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-accent border-t-transparent" />Asking the stylist…</span>
            : "✨ Why these outfits?"}
        </button>
      )}
      {error && <p role="status" className="text-sm text-muted">{error}</p>}
      {rec.outfits.map((o) => (
        <OutfitCard key={`${rec.result_id}:${o.outfit_id}`} outfit={o} resultId={rec.result_id} explained={explained?.[o.outfit_id]} />
      ))}
    </div>
  );
}
