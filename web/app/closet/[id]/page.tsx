"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { closet, type ClosetItem, type ItemFields } from "@/lib/api";
import { ItemForm } from "@/components/ItemForm";
import { Button, Card, ErrorBox, Photo, Title } from "@/components/ui";

export default function ItemPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [item, setItem] = useState<ClosetItem | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => { closet.get(id).then(setItem).catch((e) => setError(e.message)); }, [id]);

  async function save(fields: ItemFields) {
    setBusy(true); setError(null); setSaved(false);
    try { setItem(await closet.update(id, fields)); setSaved(true); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function remove() {
    if (!confirm("Delete this item and its photo? This can't be undone.")) return;
    setBusy(true);
    try { await closet.remove(id); router.push("/closet"); }
    catch (e) { setError((e as Error).message); setBusy(false); }
  }

  return (
    <>
      <Link href="/closet" className="text-sm text-accent">← Closet</Link>
      <Title sub={item ? `Worn ${item.times_worn} time${item.times_worn === 1 ? "" : "s"}` : undefined}>
        {item ? item.name || item.type : "Item"}
      </Title>
      <ErrorBox error={error} />
      {item && (
        <Card>
          <Photo src={item.image_url} alt={item.name || item.type} className="mb-4 max-h-72 w-full rounded-xl" />
          <ItemForm key={item.item_id} initial={fieldsOf(item)} submitLabel="Save changes" busy={busy} onSubmit={save} />
          {saved && <p role="status" className="mt-2 text-center text-sm text-accent">Saved.</p>}
          <Button kind="danger" className="mt-3 w-full" busy={busy} onClick={remove}>Delete item</Button>
        </Card>
      )}
    </>
  );
}

function fieldsOf(it: ClosetItem): ItemFields {
  return { category: it.category, type: it.type, name: it.name, description: it.description, attributes: it.attributes };
}
