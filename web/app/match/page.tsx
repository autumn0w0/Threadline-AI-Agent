"use client";
// Match a found item (PRD 6.3, FR-08): photo -> AI details -> confirm -> outfits from the closet.
import Link from "next/link";
import { useState } from "react";
import { emptyAttributes, match, outfits as outfitApi, uploadToS3, type FoundItem, type ItemFields, type Recommendation } from "@/lib/api";
import { ItemForm } from "@/components/ItemForm";
import { RecommendationView } from "@/components/OutfitCard";
import { PhotoPicker, checkPhoto } from "@/components/PhotoPicker";
import { Button, Card, ErrorBox, Field, Title, inputCls } from "@/components/ui";

type Step =
  | { kind: "pick" } | { kind: "working"; label: string }
  | { kind: "confirm"; found: FoundItem; preview: string }
  | { kind: "results"; found: FoundItem; preview: string; rec: Recommendation; savedId?: string };

export default function MatchPage() {
  const [step, setStep] = useState<Step>({ kind: "pick" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [refine, setRefine] = useState("");

  async function onPick(file: File) {
    const bad = checkPhoto(file);
    if (bad) return setError(bad);
    setError(null);
    const preview = URL.createObjectURL(file);
    try {
      setStep({ kind: "working", label: "Uploading photo…" });
      const up = await match.uploadUrl(file.type);
      await uploadToS3(up, file);
      setStep({ kind: "working", label: "Looking at the item…" });
      setStep({ kind: "confirm", found: await match.analyze(up.item_id, up.image_ref), preview });
    } catch (e) {
      setError((e as Error).message); setStep({ kind: "pick" });
    }
  }

  async function confirm(fields: ItemFields) {
    if (step.kind !== "confirm") return;
    setBusy(true); setError(null);
    try {
      const rec = await match.outfits(step.found.found_item_id, { ...fields, message: message.trim() || undefined });
      setStep({ kind: "results", found: step.found, preview: step.preview, rec });
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function doRefine() {
    if (step.kind !== "results" || !refine.trim()) return;
    setBusy(true); setError(null);
    try { setStep({ ...step, rec: await outfitApi.refine(step.rec.thread_id, refine) }); setRefine(""); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function saveToCloset() {
    if (step.kind !== "results") return;
    setBusy(true); setError(null);
    try { const item = await match.saveToCloset(step.found.found_item_id); setStep({ ...step, savedId: item.item_id }); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function discard() {
    if (step.kind === "confirm" || step.kind === "results") {
      await match.remove(step.found.found_item_id).catch(() => undefined);   // best effort; it expires anyway
    }
    setStep({ kind: "pick" }); setError(null); setMessage("");
  }

  return (
    <>
      <Title sub="Found something in a shop or online? See how it works with what you own. It isn't added to your closet unless you save it.">
        Match a piece
      </Title>
      <ErrorBox error={error} />
      {step.kind === "pick" && <PhotoPicker label="Photo or screenshot of the item" onPick={onPick} />}
      {step.kind === "working" && <Card><p className="animate-pulse text-center text-sm">{step.label}</p></Card>}
      {step.kind === "confirm" && (
        <Card>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={step.preview} alt="The item you found" className="mb-4 max-h-64 w-full rounded-xl object-contain" />
          <p className="mb-3 text-sm text-muted">Check the important details before we match it.</p>
          <ItemForm initial={fromFound(step.found)} unsure={step.found.suggestion?.low_confidence_fields || []}
                    submitLabel="Find outfits" busy={busy} onSubmit={confirm}>
            <Field label="What for? (optional)">
              <input className={inputCls} maxLength={1000} placeholder="e.g. would this work for the office?" value={message}
                     onChange={(e) => setMessage(e.target.value)} />
            </Field>
          </ItemForm>
          <Button kind="ghost" className="mt-2 w-full" onClick={discard}>Discard</Button>
        </Card>
      )}
      {step.kind === "results" && (
        <>
          <div className="mb-4 flex items-center gap-3 rounded-2xl border border-line bg-card p-3">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={step.preview} alt="" className="h-16 w-16 rounded-lg object-cover" />
            <div className="min-w-0 flex-1 text-sm">
              <p className="truncate font-medium">Built around your find</p>
              {step.savedId
                ? <Link href={`/closet/${step.savedId}`} className="text-accent underline">Saved to your closet</Link>
                : <button type="button" className="text-accent underline disabled:opacity-50" disabled={busy} onClick={saveToCloset}>I bought it: save to closet</button>}
            </div>
          </div>
          <form className="mb-4 flex gap-2" onSubmit={(e) => { e.preventDefault(); doRefine(); }}>
            <input aria-label="Refine" className={inputCls} value={refine} maxLength={1000} onChange={(e) => setRefine(e.target.value)} placeholder="e.g. something more formal" />
            <Button type="submit" busy={busy} disabled={!refine.trim()}>Refine</Button>
          </form>
          <RecommendationView rec={step.rec} />
          <Button kind="ghost" className="mt-6 w-full" onClick={() => { setStep({ kind: "pick" }); setMessage(""); }}>Match another piece</Button>
        </>
      )}
    </>
  );
}

function fromFound(f: FoundItem): ItemFields {
  const s = f.suggestion;
  return { category: s?.category || "", type: s?.type || "", name: s?.name || "", description: null,
           attributes: { ...emptyAttributes(), ...(s?.attributes || {}) } };
}
