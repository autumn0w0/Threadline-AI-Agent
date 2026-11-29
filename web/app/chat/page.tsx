"use client";
// One chat box (Phase 3 router): the backend decides whether to recommend, refine, or answer a closet question.
import { useEffect, useRef, useState } from "react";
import { chat, type ChatResponse } from "@/lib/api";
import { RecommendationView } from "@/components/OutfitCard";
import { Button, ErrorBox, Photo, Title, inputCls } from "@/components/ui";

type Msg = { from: "you"; text: string } | { from: "bot"; res: ChatResponse };

export default function ChatPage() {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [thread, setThread] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, busy]);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const message = text.trim();
    if (!message) return;
    setMsgs((m) => [...m, { from: "you", text: message }]);
    setText(""); setBusy(true); setError(null);
    try {
      const res = await chat(message, thread);
      if (res.recommendation) setThread(res.recommendation.thread_id);   // the next message can refine it
      setMsgs((m) => [...m, { from: "bot", res }]);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Title sub="Ask for an outfit, change the last one, or ask about your closet.">Chat</Title>
      {msgs.length === 0 && (
        <p className="rounded-2xl border border-dashed border-line p-4 text-sm text-muted">
          Try “what should I wear to a dinner?”, then “swap the shoes”, or “how many black tops do I have?”
        </p>
      )}
      <div className="space-y-3" aria-live="polite">
        {msgs.map((m, i) => m.from === "you"
          ? <p key={i} className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-accent px-3 py-2 text-sm text-accent-ink">{m.text}</p>
          : <BotReply key={i} res={m.res} />)}
        {busy && <p className="w-fit animate-pulse rounded-2xl bg-card px-3 py-2 text-sm text-muted">Thinking…</p>}
        <div ref={end} />
      </div>
      <ErrorBox error={error} />
      <form onSubmit={send} className="sticky bottom-20 mt-4 flex gap-2 bg-bg py-2">
        <input aria-label="Message" className={inputCls} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} placeholder="Message" />
        <Button type="submit" busy={busy} disabled={!text.trim()}>Send</Button>
      </form>
      {thread && <button type="button" className="text-sm text-accent" onClick={() => { setThread(null); setMsgs([]); }}>New conversation</button>}
    </>
  );
}

function BotReply({ res }: { res: ChatResponse }) {
  return (
    <div className="space-y-2">
      {!res.recommendation && <p className="w-fit max-w-[85%] whitespace-pre-line rounded-2xl rounded-bl-sm bg-card px-3 py-2 text-sm">{res.text}</p>}
      {res.closet && res.closet.items.length > 0 && (
        <ul className="grid grid-cols-4 gap-2">
          {res.closet.items.map((it) => (
            <li key={it.item_id} className="text-xs">
              <Photo src={it.image_url} alt={it.name || it.type} className="aspect-square w-full rounded-lg" />
              <p className="truncate">{it.name || it.type}</p>
            </li>
          ))}
        </ul>
      )}
      {res.recommendation && <RecommendationView rec={res.recommendation} />}
    </div>
  );
}
