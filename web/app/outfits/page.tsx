"use client";
// Outfit recommendations (PRD 6.2): ask, get ranked outfits, refine on the same thread.
import { useState } from "react";
import { outfits, type Recommendation, type RecommendInput } from "@/lib/api";
import { FORMALITY, SEASONS } from "@/lib/taxonomy";
import { RecommendationView } from "@/components/OutfitCard";
import { Button, ErrorBox, Field, Title, inputCls } from "@/components/ui";

// Chips are sent as structured fields, so a chips-only request needs no parser LLM (LLM on demand).
const OCCASIONS = ["dinner", "work", "date", "wedding", "party", "brunch", "interview", "travel"];
const WEATHER = ["hot", "mild", "cold", "rainy", "windy"];

function Pick({ label, options, value, onChange }: { label: string; options: string[]; value: string; onChange: (v: string) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className="flex flex-wrap gap-1.5">
      {options.map((o) => (
        <button type="button" role="radio" aria-checked={value === o} key={o} onClick={() => onChange(value === o ? "" : o)}
                className={`min-h-9 rounded-full border px-3 text-sm ${value === o ? "border-accent bg-soft font-medium" : "border-line bg-card"}`}>
          {o}
        </button>
      ))}
    </div>
  );
}

const NO_CHIPS = { occasion: "", formality: "", season: "", weather: "", styles: "" };

export default function OutfitsPage() {
  const [turns, setTurns] = useState<{ message: string; rec: Recommendation }[]>([]);
  const [text, setText] = useState("");
  const [chips, setChips] = useState(NO_CHIPS);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const thread = turns.at(-1)?.rec.thread_id;

  const firstInput = (): RecommendInput => ({
    message: text.trim() || undefined, occasion: chips.occasion || undefined, formality: chips.formality || undefined,
    season: chips.season || undefined, weather_context: chips.weather || undefined,
    style_preferences: chips.styles.split(",").map((x) => x.trim()).filter(Boolean),
  });
  const canAsk = !!(text.trim() || chips.occasion || chips.formality || chips.season);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    if (thread ? !text.trim() : !canAsk) return;
    setBusy(true); setError(null);
    try {
      const input = firstInput();
      const rec = thread ? await outfits.refine(thread, text.trim()) : await outfits.recommend(input);
      const asked = thread ? text.trim()
        : [input.message, input.occasion, input.formality, input.season, input.weather_context, ...(input.style_preferences || [])]
            .filter(Boolean).join(" · ");
      setTurns((t) => [...t, { message: asked, rec }]);
      setText("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Title sub={thread ? "Ask for changes, like “swap the shoes” or “more formal”." : "Pick a few chips or describe it. We'll build outfits from your closet."}>
        {thread ? "Refine your outfits" : "What's the occasion?"}
      </Title>
      <form className="mb-4 space-y-3" onSubmit={send}>
        {!thread && (
          <>
            <Field label="Occasion"><Pick label="Occasion" options={OCCASIONS} value={chips.occasion} onChange={(occasion) => setChips({ ...chips, occasion })} /></Field>
            <Field label="Dress code"><Pick label="Dress code" options={FORMALITY} value={chips.formality} onChange={(formality) => setChips({ ...chips, formality })} /></Field>
            <Field label="Season"><Pick label="Season" options={SEASONS} value={chips.season} onChange={(season) => setChips({ ...chips, season })} /></Field>
            <Field label="Weather"><Pick label="Weather" options={WEATHER} value={chips.weather} onChange={(weather) => setChips({ ...chips, weather })} /></Field>
            <Field label="Style (optional)">
              <input className={inputCls} placeholder="minimal, classic" maxLength={200} value={chips.styles}
                     onChange={(e) => setChips({ ...chips, styles: e.target.value })} />
            </Field>
          </>
        )}
        <Field label={thread ? "What should change?" : "Anything else? (optional)"}>
          <input className={inputCls} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)}
                 placeholder={thread ? "e.g. swap the shoes, more formal" : "e.g. outdoor wedding in June"} />
        </Field>
        <Button type="submit" busy={busy} disabled={thread ? !text.trim() : !canAsk} className="w-full">
          {thread ? "Refine" : "Find outfits"}
        </Button>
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
      {thread && <Button kind="ghost" className="mt-6 w-full" onClick={() => { setTurns([]); setChips(NO_CHIPS); setError(null); }}>Start a new request</Button>}
    </>
  );
}
