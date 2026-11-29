"use client";
// Who you are (temporary X-User-Id) and your style preferences (PRD 10). Every field is optional.
import { useEffect, useState } from "react";
import { me, type Preferences } from "@/lib/api";
import { DEFAULT_USER, USER_ID_PATTERN, getUserId, setUserId } from "@/lib/user";
import { COLORS } from "@/lib/taxonomy";
import { Button, Card, Chips, ErrorBox, Field, Title, inputCls } from "@/components/ui";

const EMPTY: Preferences = { preferred_colors: [], avoid_colors: [], preferred_styles: [], avoid_styles: [],
                             comfort: null, modesty: null, trend_appetite: null, locale: null };
const LEVELS = ["low", "medium", "high"] as const;

export default function MePage() {
  const [user, setUser] = useState("");
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const [styles, setStyles] = useState({ preferred: "", avoid: "" });
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function load() {
    setError(null);
    me.get().then((p) => {
      setPrefs(p);
      setStyles({ preferred: p.preferred_styles.join(", "), avoid: p.avoid_styles.join(", ") });
    }).catch((e) => { setError(e.message); setPrefs(EMPTY); });
  }
  useEffect(() => { setUser(getUserId()); load(); }, []);

  function switchUser(e: React.FormEvent) {
    e.preventDefault();
    if (!USER_ID_PATTERN.test(user)) return setError("Use letters, numbers, _ or - (up to 64).");
    setUserId(user); setStatus(`Now using “${user}”.`); load();
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!prefs) return;
    const split = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);
    setBusy(true); setError(null); setStatus(null);
    try {
      const saved = await me.put({ ...prefs, preferred_styles: split(styles.preferred), avoid_styles: split(styles.avoid),
                                   locale: prefs.locale?.trim() || null });
      setPrefs(saved);
      setStyles({ preferred: saved.preferred_styles.join(", "), avoid: saved.avoid_styles.join(", ") });
      setStatus("Preferences saved. New suggestions will use them.");
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  const set = (patch: Partial<Preferences>) => prefs && setPrefs({ ...prefs, ...patch });

  return (
    <>
      <Title sub="Everything here is optional. You can change or clear it any time.">You</Title>
      <ErrorBox error={error} />
      {status && <p role="status" className="mb-3 rounded-xl bg-soft p-3 text-sm">{status}</p>}
      <Card className="mb-4">
        <form onSubmit={switchUser} className="space-y-2">
          <Field label="Profile ID" hint={<span className="text-xs font-normal text-muted">(test sign-in until accounts exist)</span>}>
            <input className={inputCls} value={user} onChange={(e) => setUser(e.target.value)} placeholder={DEFAULT_USER} />
          </Field>
          <Button kind="ghost" type="submit" className="w-full">Switch profile</Button>
        </form>
      </Card>
      {prefs && (
        <Card>
          <form onSubmit={save} className="space-y-4">
            <Field label="Colours you love">
              <Chips label="Colours you love" swatches options={COLORS} value={prefs.preferred_colors}
                     onChange={(v) => set({ preferred_colors: v, avoid_colors: prefs.avoid_colors.filter((c) => !v.includes(c)) })} />
            </Field>
            <Field label="Colours to avoid">
              <Chips label="Colours to avoid" swatches options={COLORS} value={prefs.avoid_colors}
                     onChange={(v) => set({ avoid_colors: v, preferred_colors: prefs.preferred_colors.filter((c) => !v.includes(c)) })} />
            </Field>
            <Field label="Styles you like">
              <input className={inputCls} placeholder="minimal, classic" value={styles.preferred} onChange={(e) => setStyles({ ...styles, preferred: e.target.value })} />
            </Field>
            <Field label="Styles to avoid">
              <input className={inputCls} placeholder="boho" value={styles.avoid} onChange={(e) => setStyles({ ...styles, avoid: e.target.value })} />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Comfort matters">
                <select className={inputCls} value={prefs.comfort || ""} onChange={(e) => set({ comfort: (e.target.value || null) as Preferences["comfort"] })}>
                  <option value="">No preference</option>{LEVELS.map((l) => <option key={l}>{l}</option>)}
                </select>
              </Field>
              <Field label="Coverage">
                <select className={inputCls} value={prefs.modesty || ""} onChange={(e) => set({ modesty: (e.target.value || null) as Preferences["modesty"] })}>
                  <option value="">No preference</option>{LEVELS.map((l) => <option key={l}>{l}</option>)}
                </select>
              </Field>
              <Field label="Trends">
                <select className={inputCls} value={prefs.trend_appetite || ""} onChange={(e) => set({ trend_appetite: (e.target.value || null) as Preferences["trend_appetite"] })}>
                  <option value="">No preference</option>
                  <option value="classic">Classic</option><option value="balanced">Balanced</option><option value="trend_forward">Trend-forward</option>
                </select>
              </Field>
              <Field label="Locale">
                <input className={inputCls} placeholder="en-GB" value={prefs.locale || ""} onChange={(e) => set({ locale: e.target.value })} />
              </Field>
            </div>
            <Button type="submit" busy={busy} className="w-full">Save preferences</Button>
          </form>
        </Card>
      )}
    </>
  );
}
