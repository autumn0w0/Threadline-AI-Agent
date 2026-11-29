"use client";
// Outfit recommendations (PRD 6.2): ask, get ranked outfits, refine on the same thread.
import { useState } from "react";
import { outfits, type Recommendation } from "@/lib/api";
import { RecommendationView } from "@/components/OutfitCard";
import { Button, ErrorBox, Title, inputCls } from "@/components/ui";

const STARTERS = ["Dinner with friends, smart casual", "Job interview at an office", "Weekend brunch, it's cold and rainy"];

export default function OutfitsPage() {
  const [turns, setTurns] = useState<{ message: string; rec: Recommendation }[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const thread = turns.at(-1)?.rec.thread_id;

  async function send(message: string) {
    if (!message.trim()) return;
    setBusy(true); setError(null);
    try {
      const rec = thread ? await outfits.refine(thread, message) : await outfits.recommend(message);
      setTurns((t) => [...t, { message, rec }]);
      setText("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Title sub={thread ? "Ask for changes, like “swap the shoes” or “more formal”." : "Tell us where you're going. We'll build outfits from your closet."}>
        {thread ? "Refine your outfits" : "What's the occasion?"}
      </Title>
      {!thread && (
        <div className="mb-3 flex flex-wrap gap-2">
          {STARTERS.map((s) => (
            <button key={s} type="button" className="min-h-9 rounded-full border border-line bg-card px-3 text-sm" disabled={busy} onClick={() => send(s)}>{s}</button>
          ))}
        </div>
      )}
      <form className="mb-4 flex gap-2" onSubmit={(e) => { e.preventDefault(); send(text); }}>
        <input aria-label={thread ? "Refine" : "Occasion"} className={inputCls} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)}
               placeholder={thread ? "e.g. swap the shoes" : "e.g. a wedding in June, outdoors"} />
        <Button type="submit" busy={busy} disabled={!text.trim()}>{thread ? "Refine" : "Go"}</Button>
      </form>
      <ErrorBox error={error} />
      <div className="space-y-6">
        {[...turns].reverse().map(({ message, rec }, i) => (
          <section key={rec.result_id} className={i > 0 ? "opacity-70" : ""}>
            <p className="mb-2 text-sm"><span className="text-muted">You asked:</span> {message}</p>
            <RecommendationView rec={rec} />
          </section>
        ))}
      </div>
      {thread && <Button kind="ghost" className="mt-6 w-full" onClick={() => { setTurns([]); setError(null); }}>Start a new request</Button>}
    </>
  );
}
