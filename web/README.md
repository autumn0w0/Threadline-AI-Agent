# Threadline web app

Mobile-first Next.js app for Threadline. It talks to the FastAPI backend only through the
public API (`/api/v1`), so it works with any running backend.

```bash
cd web
cp .env.example .env.local      # NEXT_PUBLIC_API_URL, default http://localhost:8000/api/v1
npm install
npm run dev                     # http://localhost:3001 (Langfuse already uses 3000)
```

Before the first run:

- **API CORS:** the backend's `CORS_ALLOWED_ORIGINS` must include this app's origin. The default,
  `http://localhost:3001`, already does.
- **S3 CORS:** photos go straight from the browser to S3, so the bucket needs a CORS rule for this
  origin. See [`../setup/s3/README.md`](../setup/s3/README.md). Without it, adding an item fails at
  "Uploading photo…".
- **Who you are:** there is no sign-in yet. The app sends `X-User-Id` from the **Me** tab
  (default `demo_user`, the user `scripts/seed_demo_closet.py` fills).

## Screens

| Tab | What it does | API |
| --- | --- | --- |
| Closet | Browse with category / colour / season / style filters; add (photo → AI details → review → save); edit; delete | `/closet/items*` |
| Outfits | Occasion / dress code / season / weather chips (sent as fields, so no parser LLM) plus optional text; ranked outfits with template reasons and swaps; "Why these outfits?" asks the stylist on demand; refine on the same thread; feedback (like, not for me, save, wearing it, swap) | `/outfits/recommend`, `/outfits/results/{id}/explain`, `/outfits/{thread}/refine`, `/outfits/results/{id}/feedback` |
| Match | Photo of a piece you found → confirm details → outfits built around it → refine, or save it to the closet if you buy it | `/match/*` |
| Chat | One box; the backend's router picks recommend, refine or a closet question | `/chat` |
| Me | Switch the test profile; preferred / avoided colours and styles, comfort, coverage, trends, locale | `/me/preferences` |

## Checks

```bash
npm run typecheck
npm run build
```
