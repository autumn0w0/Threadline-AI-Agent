"use client";
// Add a garment (PRD 6.1): upload-url -> PUT to S3 -> AI analysis -> review -> save.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { closet, emptyAttributes, uploadToS3, type ItemFields, type Suggestion, type UploadUrl } from "@/lib/api";
import { ItemForm } from "@/components/ItemForm";
import { PhotoPicker, checkPhoto } from "@/components/PhotoPicker";
import { Button, Card, ErrorBox, Title } from "@/components/ui";

type Step = { kind: "pick" } | { kind: "working"; label: string } | { kind: "review"; up: UploadUrl; preview: string; suggestion: Suggestion | null };

export default function AddItemPage() {
  const router = useRouter();
  const [step, setStep] = useState<Step>({ kind: "pick" });
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function onPick(file: File) {
    const bad = checkPhoto(file);
    if (bad) return setError(bad);
    setError(null);
    const preview = URL.createObjectURL(file);
    let up: UploadUrl | null = null;
    let uploaded = false;
    try {
      setStep({ kind: "working", label: "Uploading photo…" });
      up = await closet.uploadUrl(file.type);
      await uploadToS3(up, file);
      uploaded = true;
      setStep({ kind: "working", label: "Looking at your garment…" });
      const { suggestion } = await closet.analyze(up.item_id, up.image_ref);
      if (!suggestion.is_garment) {
        setStep({ kind: "pick" });
        return setError("That photo doesn't look like a clothing item. Try a clearer photo of one garment.");
      }
      setStep({ kind: "review", up, preview, suggestion });
    } catch (e) {
      // the photo is uploaded but the analysis failed: let the user fill the details in by hand
      if (up && uploaded) {
        setError(`${(e as Error).message} You can enter the details yourself.`);
        setStep({ kind: "review", up, preview, suggestion: null });
      } else {
        setError((e as Error).message);
        setStep({ kind: "pick" });
      }
    }
  }

  async function save(fields: ItemFields) {
    if (step.kind !== "review") return;
    setSaving(true); setError(null);
    try {
      const item = await closet.create(step.up.item_id, step.up.image_ref, fields);
      router.push(`/closet/${item.item_id}`);
    } catch (e) {
      setError((e as Error).message); setSaving(false);
    }
  }

  return (
    <>
      <Link href="/closet" className="text-sm text-accent">← Closet</Link>
      <Title sub="Take or upload a photo of one garment. We suggest the details; you check them.">Add an item</Title>
      <ErrorBox error={error} />
      {step.kind === "pick" && <PhotoPicker label="Take or choose a photo" onPick={onPick} />}
      {step.kind === "working" && <Card><p className="animate-pulse text-center text-sm">{step.label}</p></Card>}
      {step.kind === "review" && (
        <Card>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={step.preview} alt="Your photo" className="mb-4 max-h-72 w-full rounded-xl object-contain" />
          {step.suggestion && <p className="mb-3 text-sm text-muted">Here&apos;s what we saw. Fix anything that&apos;s wrong, then save.</p>}
          <ItemForm
            initial={fromSuggestion(step.suggestion)}
            unsure={step.suggestion?.low_confidence_fields || []}
            submitLabel="Save to closet" busy={saving} onSubmit={save}>
          </ItemForm>
          <Button kind="ghost" className="mt-2 w-full" onClick={() => { setStep({ kind: "pick" }); setError(null); }}>Use a different photo</Button>
        </Card>
      )}
    </>
  );
}

function fromSuggestion(s: Suggestion | null): ItemFields {
  return {
    category: s?.category || "", type: s?.type || "", name: s?.name || "", description: s?.description || null,
    attributes: { ...emptyAttributes(), ...(s?.attributes || {}) },
  };
}
