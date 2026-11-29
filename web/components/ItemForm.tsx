"use client";
// The editable garment fields, used to review an AI suggestion, edit a closet item,
// and confirm a found item before matching. Uncertain AI fields are labelled.
import { useState } from "react";
import type { Attributes, ItemFields } from "@/lib/api";
import { CATEGORIES, COLORS, FORMALITY, PATTERNS, SEASONS } from "@/lib/taxonomy";
import { Button, Chips, Field, Unsure, inputCls } from "./ui";

export function ItemForm({ initial, unsure = [], submitLabel, busy, onSubmit, children }: {
  initial: ItemFields; unsure?: string[]; submitLabel: string; busy?: boolean;
  onSubmit: (f: ItemFields) => void; children?: React.ReactNode;
}) {
  const [f, setF] = useState<ItemFields>(initial);
  const [styles, setStyles] = useState((initial.attributes.style || []).join(", "));
  const attr = (patch: Partial<Attributes>) => setF({ ...f, attributes: { ...f.attributes, ...patch } });
  const flag = (name: string) => (unsure.includes(name) ? <Unsure /> : null);

  return (
    <form className="space-y-4" onSubmit={(e) => {
      e.preventDefault();
      onSubmit({
        ...f, name: f.name?.trim() || null, description: f.description?.trim() || null, type: f.type.trim(),
        attributes: { ...f.attributes, style: styles.split(",").map((s) => s.trim()).filter(Boolean) },
      });
    }}>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Category" hint={flag("category")}>
          <select required className={inputCls} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>
            <option value="" disabled>Pick one</option>
            {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
          </select>
        </Field>
        <Field label="Type" hint={flag("type")}>
          <input required maxLength={60} className={inputCls} placeholder="e.g. shirt" value={f.type}
                 onChange={(e) => setF({ ...f, type: e.target.value })} />
        </Field>
      </div>
      <Field label="Name (optional)" hint={flag("name")}>
        <input maxLength={120} className={inputCls} placeholder="e.g. Green linen shirt" value={f.name || ""}
               onChange={(e) => setF({ ...f, name: e.target.value })} />
      </Field>
      <Field label="Colours" hint={flag("colors")}>
        <Chips label="Colours" options={COLORS} value={f.attributes.colors} swatches onChange={(colors) => attr({ colors })} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Pattern" hint={flag("pattern")}>
          <select className={inputCls} value={f.attributes.pattern || ""} onChange={(e) => attr({ pattern: e.target.value || null })}>
            <option value="">Not sure</option>
            {PATTERNS.map((p) => <option key={p}>{p}</option>)}
          </select>
        </Field>
        <Field label="Formality" hint={flag("formality")}>
          <select className={inputCls} value={f.attributes.formality || ""} onChange={(e) => attr({ formality: e.target.value || null })}>
            <option value="">Not sure</option>
            {FORMALITY.map((p) => <option key={p}>{p}</option>)}
          </select>
        </Field>
      </div>
      <Field label="Seasons" hint={flag("seasons")}>
        <Chips label="Seasons" options={SEASONS} value={f.attributes.seasons} onChange={(seasons) => attr({ seasons })} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Material" hint={flag("material")}>
          <input className={inputCls} placeholder="Not sure" value={f.attributes.material || ""}
                 onChange={(e) => attr({ material: e.target.value || null })} />
        </Field>
        <Field label="Style tags" hint={flag("style")}>
          <input className={inputCls} placeholder="minimal, street" value={styles} onChange={(e) => setStyles(e.target.value)} />
        </Field>
      </div>
      {children}
      <Button type="submit" busy={busy} className="w-full">{submitLabel}</Button>
    </form>
  );
}
