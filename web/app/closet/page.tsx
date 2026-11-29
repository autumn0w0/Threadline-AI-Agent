"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { closet, type ClosetItem } from "@/lib/api";
import { CATEGORIES, COLORS, SEASONS } from "@/lib/taxonomy";
import { ErrorBox, Photo, Title, inputCls } from "@/components/ui";

export default function ClosetPage() {
  const [items, setItems] = useState<ClosetItem[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState({ category: "", color: "", season: "", style: "" });

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      closet.list({ ...filters, limit: "200" })
        .then((r) => { if (live) { setItems(r.items); setTotal(r.total); setError(null); } })
        .catch((e) => live && setError(e.message));
    }, filters.style ? 300 : 0);   // wait for typing to pause on the free-text filter
    return () => { live = false; clearTimeout(t); };
  }, [filters]);

  const set = (k: keyof typeof filters) => (e: React.ChangeEvent<HTMLSelectElement | HTMLInputElement>) =>
    setFilters({ ...filters, [k]: e.target.value });
  const filtered = Object.values(filters).some(Boolean);

  return (
    <>
      <div className="flex items-start justify-between gap-3">
        <Title sub={items ? `${total} item${total === 1 ? "" : "s"}${filtered ? " match" : ""}` : "Loading…"}>Your closet</Title>
        <Link href="/closet/add" className="flex min-h-11 items-center rounded-xl bg-accent px-4 text-sm font-medium text-accent-ink">+ Add</Link>
      </div>
      <div className="mb-4 grid grid-cols-2 gap-2">
        <select aria-label="Category" className={inputCls} value={filters.category} onChange={set("category")}>
          <option value="">All categories</option>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}
        </select>
        <select aria-label="Colour" className={inputCls} value={filters.color} onChange={set("color")}>
          <option value="">Any colour</option>{COLORS.map((c) => <option key={c}>{c}</option>)}
        </select>
        <select aria-label="Season" className={inputCls} value={filters.season} onChange={set("season")}>
          <option value="">Any season</option>{SEASONS.map((c) => <option key={c}>{c}</option>)}
        </select>
        <input aria-label="Style tag" className={inputCls} placeholder="Style tag" value={filters.style} onChange={set("style")} />
      </div>
      <ErrorBox error={error} />
      {items && items.length === 0 && (
        <p className="rounded-2xl border border-dashed border-line p-6 text-center text-sm text-muted">
          {filtered ? "Nothing matches these filters." : <>Your closet is empty. <Link className="text-accent underline" href="/closet/add">Add your first item</Link>.</>}
        </p>
      )}
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {items?.map((it) => (
          <li key={it.item_id}>
            <Link href={`/closet/${it.item_id}`} className="block rounded-2xl border border-line bg-card p-2">
              <Photo src={it.image_url} alt={it.name || it.type} className="aspect-square w-full rounded-xl" />
              <p className="mt-1.5 truncate text-sm font-medium">{it.name || it.type}</p>
              <p className="truncate text-xs text-muted">{[it.category, ...it.attributes.colors].join(" · ")}</p>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
