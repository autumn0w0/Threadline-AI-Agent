// Temporary identity: the X-User-Id the API expects until real sign-in exists.
const KEY = "threadline.userId";
export const DEFAULT_USER = "demo_user";   // matches scripts/seed_demo_closet.py
export const USER_ID_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;

export function getUserId(): string {
  try {
    return (typeof window !== "undefined" && localStorage.getItem(KEY)) || DEFAULT_USER;
  } catch {
    return DEFAULT_USER;
  }
}

export function setUserId(id: string): void {
  try { localStorage.setItem(KEY, id); } catch { /* private mode: falls back to the default */ }
}
