// Typed client for the Threadline API (see /docs on the backend). Every call sends X-User-Id,
// the temporary identity header, until real auth replaces it.
import { getUserId } from "./user";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1").replace(/\/$/, "");

export type Attributes = {
  colors: string[]; material: string | null; pattern: string | null; style: string[];
  formality: string | null; seasons: string[];
};
export type ItemFields = { category: string; type: string; name?: string | null; description?: string | null; attributes: Attributes };
export type Suggestion = ItemFields & {
  is_garment: boolean; category: string | null; type: string | null;
  confidence: Record<string, number>; low_confidence_fields: string[];
};
export type UploadUrl = { item_id: string; image_ref: string; upload_url: string; expires_in: number; required_headers: Record<string, string> };
export type ClosetItem = ItemFields & {
  item_id: string; image_ref: string; image_url: string | null; confidence: Record<string, number>;
  user_edited: string[]; times_worn: number; last_worn_at: string | null; created_at: string;
};
export type OutfitItem = { item_id: string; slot: string; category: string; type: string; name: string | null; colors: string[]; image_url: string | null; owned: boolean };
export type Outfit = {
  outfit_id: string; rank: number; score: number; sub_scores: Record<string, number>; items: OutfitItem[];
  summary: string; reasons: string[]; swaps: { slot: string; item: OutfitItem; score: number }[]; missing_slots: string[];
};
export type Recommendation = {
  thread_id: string; request_id: string; result_id: string; outfits: Outfit[];
  reason_source: "llm" | "template" | "none"; note: string | null; found_item_id: string | null;
  request: Record<string, unknown>; parse_source?: "llm" | "keywords" | "structured" | null;
};
export type Explanation = { result_id: string; reason_source: "llm" | "template" | "none";
  outfits: { outfit_id: string; summary: string; reasons: string[] }[] };
/** Recommend inputs. Chips go in their own fields; with no message the backend skips the parser LLM. */
export type RecommendInput = {
  message?: string; occasion?: string; formality?: string; season?: string;
  weather_context?: string; style_preferences?: string[];
};
export type FoundItem = {
  found_item_id: string; image_ref: string; image_url: string | null; status: "draft" | "confirmed";
  suggestion: Suggestion | null; category: string | null; type: string | null; name: string | null;
  attributes: Attributes; saved_item_id: string | null; created_at: string;
};
export type ChatResponse = {
  intent: "recommend" | "refine" | "match" | "closet_query" | "other"; route_source: "llm" | "rules"; text: string;
  recommendation: Recommendation | null; closet: { text: string; total: number; items: OutfitItem[] } | null;
};
export type FeedbackAction = "like" | "dislike" | "save" | "wear" | "skip" | "swap";
export type Preferences = {
  preferred_colors: string[]; avoid_colors: string[]; preferred_styles: string[]; avoid_styles: string[];
  comfort: "low" | "medium" | "high" | null; modesty: "low" | "medium" | "high" | null;
  trend_appetite: "classic" | "balanced" | "trend_forward" | null; locale: string | null; updated_at?: string | null;
};

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

/** FastAPI errors are {detail: string} or {detail: [{loc, msg}]}; turn either into one readable line. */
function readDetail(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown })?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d: { loc?: unknown[]; msg?: string }) =>
      [d.loc?.filter((l) => l !== "body").join("."), (d.msg || "").replace(/^Value error, /, "")].filter(Boolean).join(": ")
    ).join("; ");
  }
  return fallback;
}

export async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      method,
      headers: { "X-User-Id": getUserId(), ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, `Can't reach the API at ${API_URL}. Is the backend running?`);
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, readDetail(data, `${res.status} ${res.statusText}`));
  return data as T;
}

/** Step 2 of both add flows: PUT the photo straight to S3 with the presigned URL. */
export async function uploadToS3(u: UploadUrl, file: File): Promise<void> {
  let res: Response;
  try {
    res = await fetch(u.upload_url, { method: "PUT", headers: u.required_headers, body: file });
  } catch {
    throw new ApiError(0, "Upload to storage was blocked. The S3 bucket needs a CORS rule for this site (see web/README.md).");
  }
  if (!res.ok) throw new ApiError(res.status, `Upload failed (${res.status})`);
}

export const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp", "image/heic"];

export const closet = {
  list: (q: Record<string, string | undefined>) => {
    const params = new URLSearchParams(Object.entries(q).filter(([, v]) => v) as [string, string][]);
    return api<{ items: ClosetItem[]; total: number }>("GET", `/closet/items?${params}`);
  },
  get: (id: string) => api<ClosetItem>("GET", `/closet/items/${id}`),
  uploadUrl: (content_type: string) => api<UploadUrl>("POST", "/closet/items/upload-url", { content_type }),
  analyze: (id: string, image_ref: string) =>
    api<{ item_id: string; image_ref: string; suggestion: Suggestion }>("POST", `/closet/items/${id}/analyze`, { image_ref }),
  create: (item_id: string, image_ref: string, fields: ItemFields) =>
    api<ClosetItem>("POST", "/closet/items", { item_id, image_ref, ...fields }),
  update: (id: string, fields: Partial<ItemFields>) => api<ClosetItem>("PATCH", `/closet/items/${id}`, fields),
  remove: (id: string) => api<void>("DELETE", `/closet/items/${id}`),
};

export const outfits = {
  recommend: (input: RecommendInput) => api<Recommendation>("POST", "/outfits/recommend", input),
  /** "Why this outfit?": the stylist writes the reasons on demand; a second call returns the stored ones. */
  explain: (result_id: string) => api<Explanation>("POST", `/outfits/results/${result_id}/explain`),
  refine: (thread_id: string, message: string) => api<Recommendation>("POST", `/outfits/${thread_id}/refine`, { message }),
  feedback: (result_id: string, body: { outfit_id: string; action: FeedbackAction; slot?: string; item_id?: string }) =>
    api<{ feedback_id: string }>("POST", `/outfits/results/${result_id}/feedback`, body),
};

export const match = {
  uploadUrl: (content_type: string) => api<UploadUrl>("POST", "/match/upload-url", { content_type }),
  analyze: (id: string, image_ref: string) => api<FoundItem>("POST", `/match/${id}/analyze`, { image_ref }),
  outfits: (id: string, fields: ItemFields & { message?: string }) => api<Recommendation>("POST", `/match/${id}/outfits`, fields),
  saveToCloset: (id: string) => api<ClosetItem>("POST", `/match/${id}/save-to-closet`),
  remove: (id: string) => api<void>("DELETE", `/match/${id}`),
};

export const chat = (message: string, thread_id?: string | null, found_item_id?: string | null) =>
  api<ChatResponse>("POST", "/chat", { message, thread_id: thread_id || undefined, found_item_id: found_item_id || undefined });

export const me = {
  get: () => api<Preferences>("GET", "/me/preferences"),
  put: (p: Preferences) => api<Preferences>("PUT", "/me/preferences", p),
};

export const emptyAttributes = (): Attributes =>
  ({ colors: [], material: null, pattern: null, style: [], formality: null, seasons: [] });
