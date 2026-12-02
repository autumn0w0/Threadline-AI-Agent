"""Live smoke test for Threadline Phase 3 as qa_user (uvicorn on :8765). Usage: python scripts/qa_smoke_phase3.py report.json. ~15 LLM calls."""
import io, json, sys, time
import requests
from PIL import Image, ImageDraw

BASE = "http://localhost:8765/api/v1"
H = {"X-User-Id": "qa_user"}
OUT = sys.argv[1]
report = []

def png(color, shape):
    img = Image.new("RGB", (512, 512), "white"); d = ImageDraw.Draw(img)
    if shape == "tshirt":
        d.polygon([(150,120),(210,90),(302,90),(362,120),(440,190),(390,240),(350,210),(350,430),(162,430),(162,210),(122,240),(72,190)], fill=color, outline="black")
        d.arc((215,70,297,130), 0, 180, fill="black", width=4)
    else:
        d.rectangle((150,100,362,420), fill=color)
    b = io.BytesIO(); img.save(b, "PNG"); return b.getvalue()

def step(name, method, path, expect=200, **kw):
    t = time.time()
    r = requests.request(method, BASE + path, headers=H, timeout=180, **kw)
    ok = r.status_code == expect
    body = r.json() if r.headers.get("content-type","").startswith("application/json") else None
    report.append({"step": name, "request": f"{method} {path}", "payload": kw.get("json"), "expected": expect,
                   "status": r.status_code, "ok": ok, "seconds": round(time.time()-t, 1), "body": body})
    print(f"{'PASS' if ok else 'FAIL'} {name}: {r.status_code} ({round(time.time()-t,1)}s)")
    return body

def upload(prefix, color, shape):
    up = step(f"{prefix} upload-url", "POST", f"/{prefix}/upload-url" if prefix=="match" else "/closet/items/upload-url",
              json={"content_type": "image/png"})
    r = requests.put(up["upload_url"], data=png(color, shape), headers=up["required_headers"], timeout=60)
    print(f"{'PASS' if r.ok else 'FAIL'} S3 PUT: {r.status_code}")
    return up

CLOSET = [("top","oxford shirt","white","smart casual"),("top","t-shirt","navy","casual"),("bottom","chinos","beige","smart casual"),
          ("bottom","jeans","blue","casual"),("footwear","loafers","brown","smart casual"),("footwear","sneakers","white","casual"),
          ("outerwear","blazer","navy","business"),("dress","slip dress","black","formal"),("accessory","belt","brown","smart casual")]
existing = requests.get(BASE + "/closet/items", headers=H, timeout=30).json()
if not existing.get("items"):
    for cat, typ, col, form in CLOSET:
        up = upload("closet", col, "box")
        step(f"add closet item {typ}", "POST", "/closet/items", expect=201, json={
            "item_id": up["item_id"], "image_ref": up["image_ref"], "category": cat, "type": typ, "name": f"{col} {typ}",
            "attributes": {"colors": [col], "formality": form}})

# 1 recommend
rec = step("recommend", "POST", "/outfits/recommend", json={"message": "Dinner with friends on Friday, smart casual"})
thread = rec and rec["thread_id"]
# 2 refine
step("refine swap shoes", "POST", f"/outfits/{thread}/refine", json={"message": "swap the shoes for something more casual"})
# 3 match
up = upload("match", "green", "tshirt")
fid = up["item_id"]
ana = step("match analyze", "POST", f"/match/{fid}/analyze", json={"image_ref": up["image_ref"]})
sug = (ana or {}).get("suggestion") or {}
m = step("match outfits", "POST", f"/match/{fid}/outfits", json={
    "category": sug.get("category") or "top", "type": sug.get("type") or "t-shirt", "name": "Green tee",
    "attributes": {"colors": ["green"], "formality": "casual"}, "message": "weekend brunch"})
mthread = m and m["thread_id"]
step("match refine", "POST", f"/outfits/{mthread}/refine", json={"message": "make it a bit dressier"})
# 4 chat
step("chat closet_query", "POST", "/chat", json={"message": "How many tops do I have?"})
step("chat recommend", "POST", "/chat", json={"message": "What should I wear to a job interview?"})
step("chat refine", "POST", "/chat", json={"message": "swap the shoes", "thread_id": thread})
step("chat match", "POST", "/chat", json={"message": "Would this work for the office?", "found_item_id": fid})
step("chat other", "POST", "/chat", json={"message": "hello, what can you do?"})
step("chat non-english", "POST", "/chat", json={"message": "¿Qué me pongo para una boda?"})
step("chat whitespace (BUG-1)", "POST", "/chat", expect=422, json={"message": "   "})


def check(name, ok, detail):
    report.append({"step": name, "ok": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")


# BUG-8: swap the shoes twice on a fresh thread; outfits must still have shoes
r = step("double-swap: recommend", "POST", "/outfits/recommend", json={"message": "Dinner with friends, smart casual"})
t2 = r and r["thread_id"]
step("double-swap: swap 1", "POST", f"/outfits/{t2}/refine", json={"message": "swap the shoes"})
r = step("double-swap: swap 2", "POST", f"/outfits/{t2}/refine", json={"message": "swap the shoes"}) or {}
outs = r.get("outfits") or []
check("double-swap (BUG-8): every outfit has shoes", outs and all(any(i["slot"] == "shoes" for i in o["items"]) for o in outs),
      f"{len(outs)} outfits, note={r.get('note')!r}")

# BUG-9: formal wedding; qa_user owns shoes (smart casual, casual) but none fit formal
r = step("formal wedding", "POST", "/outfits/recommend", json={"message": "Black tie wedding, formal"}) or {}
note = r.get("note") or ""
check("formal wedding (BUG-9): note does not say to add shoes", "Add shoes" not in note, f"note={note!r}")
# isolation
requests_other = requests.post(BASE + f"/outfits/{thread}/refine", headers={"X-User-Id": "qa_user_b"}, json={"message": "x"}, timeout=30)
report.append({"step": "other user refine", "expected": 404, "status": requests_other.status_code, "ok": requests_other.status_code == 404})
print(f"{'PASS' if requests_other.status_code==404 else 'FAIL'} other user refine: {requests_other.status_code}")
step("match delete", "DELETE", f"/match/{fid}", expect=204)
json.dump(report, open(OUT, "w"), indent=1, default=str)
