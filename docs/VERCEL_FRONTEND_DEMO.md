# Frontend-only live demo on Vercel (no backend)

This is the **recommended public demo**: a recruiter opens one URL and uses the whole product. There is no backend to host, no
database, no API key and no paid service. Everything is a static site on Vercel Hobby (free).

> Nothing has been deployed by the author of this repository. The steps below are what *you* do in the Vercel dashboard. Until
> then the README's LIVE DEMO line is a placeholder; do not publish a URL you have not opened yourself.

## Exact Vercel settings

| Setting | Value |
|---|---|
| Git repository | `vipinswarnkar/resolveAi` (import it from GitHub) |
| **Root Directory** | `frontend` |
| Framework Preset | **Vite** (also pinned in `frontend/vercel.json`) |
| Install Command | `npm ci` (from `vercel.json`) |
| **Build Command** | `npm run build` (runs `tsc -b && vite build`) |
| **Output Directory** | `dist` |
| Node.js version | 20.x or newer (the Vercel default) |
| **Environment variable** | `VITE_DEMO_MODE` = `true` (Production, Preview and Development) |
| *Not needed* | `VITE_API_BASE_URL`, and every other variable. Leave them unset |

`frontend/vercel.json` already contains: the framework, install, build and output settings; the **SPA rewrite**
(`/(.*)` to `/index.html`, so refreshing or opening a deep link such as `/complaints/…/investigation` works); long-lived caching
for `/assets/*`; and security headers including a Content-Security-Policy whose `connect-src` is `'self'` only (the demo makes no
network calls, and the policy would block one).

`VITE_DEMO_MODE` is read **at build time**. If you add or change it after the first deploy, press **Redeploy** (without the build
cache) so the new build picks it up.

## Deploy, step by step

1. Sign in to vercel.com with GitHub. **Add New → Project** and import the repository.
2. Under *Configure Project* set **Root Directory** to `frontend` (use *Edit* next to it).
3. Confirm Framework Preset **Vite**, Build Command `npm run build`, Output Directory `dist`.
4. Open **Environment Variables** and add `VITE_DEMO_MODE` = `true`.
5. Press **Deploy**. It takes about a minute.
6. Open the URL Vercel shows. You should see the ResolveAI landing page with a **DEMO MODE** badge and the two buttons *Start
   Interactive Demo* and *Explore Sample Investigation*.
7. Paste that URL into the README's LIVE DEMO line.

Check it worked: open the browser's developer tools, Network tab, and use the demo. You will see only files from your own Vercel
domain; there are no `/api` requests and nothing to any other host.

## How the demo works (in one paragraph)

With `VITE_DEMO_MODE=true` the app's single network function (`frontend/src/api/client.ts`) does not call `fetch`. It hands the
request to an in-browser engine (`frontend/src/demo/engine.ts`) that answers about 40 endpoints from **fixtures recorded from the
real backend running in mock mode** (the real API, the real rule engine, the real extractors and the real eight-agent LangGraph),
plus progress saved in `localStorage`. The same pages and components as the full app render the results, so the interface is the
real one. Without the variable (the default), the app talks to the real API and the engine is **not part of the bundle** (the
build aliases it to an empty stub; `npm run check:bundle` and a test cover this).

## What is real and what is simulated

| Real, in the browser | Simulated or absent |
|---|---|
| The real ResolveAI interface and routes | No backend, database, LangGraph, language model, web search or OCR runs |
| Output recorded from the real mock-mode workflow: findings, evidence extraction, routing decision, draft, validation, filing guidance, follow-ups | Agent durations are scheduled (progress is a pure function of elapsed time); the service-not-delivered scenario shows a *simulated* transient failure and retry |
| Form validation, draft editing (amounts re-checked), approval gate, tracker, reset, persistence across refresh | Uploaded files are **not read**: only the bundled sample evidence has extraction, labelled "computed ahead of time" |
| Rules (not a model) pick the channel, exactly as in the full app | Research is the mock provider's demo content; legal pointers are a curated list marked *needs verification*; **not legal advice** |
| | Nothing is filed anywhere. No government portal is contacted and **no filing confirmation or acknowledgement number is ever created**; the visitor may type a reference of their own |
| | Sign-in and registration are closed in this build |

A complaint a visitor types is matched to the closest of the five scenarios by category and wording, and that scenario's recorded
run is personalised with their company, product and amount by text substitution. It is a demonstration of the flow, not an analysis
of their text.

## The five scenarios

| Key | Fictional company | What it shows |
|---|---|---|
| `damaged_ecommerce_product` | KartNest Online Pvt Ltd | Damaged goods; replacement refused without an unboxing video; National Consumer Helpline route |
| `refund_not_received` | QuickBazaar Retail Pvt Ltd | Promised refund missing; invoice total and bank credit disagree, so the evidence agent flags an inconsistency |
| `defective_electronic_product` | PulseTech Wearables Pvt Ltd | Smartwatch battery swells inside warranty; warranty analysis |
| `service_not_delivered` | SkillBridge Learning Pvt Ltd | Paid course never activated; the supervisor retries a research agent after a simulated timeout |
| `misleading_advertisement` | CoolBreeze Appliances Pvt Ltd | "Free installation" charged at delivery; order number differs between documents |

## Refreshing the recorded fixtures

The fixtures in `frontend/src/demo/fixtures/` are generated, not hand-written. After a backend change that affects the output:

```bash
cd backend
.venv/bin/python scripts/record_demo_fixtures.py ../frontend/src/demo/fixtures
cd ../frontend && npx vitest run src/demo && VITE_DEMO_MODE=true npm run build
```

The recorder runs the real app in-process on a temporary SQLite database in `MOCK_MODE` (no network, no keys) and prints the channel it
recorded for each scenario next to the expected one.

## Run it locally

```bash
cd frontend
npm ci
VITE_DEMO_MODE=true npm run dev          # http://localhost:5173, no backend needed
# or, as a production build exactly like Vercel's:
VITE_DEMO_MODE=true npm run build && npx vite preview --port 4173
npm run check:bundle                      # no loopback URLs, no secret-looking values in dist/
```

Browser test of the whole journey against that build, with no backend running:

```bash
E2E_FRONTEND_DEMO=1 E2E_BASE_URL=http://localhost:4173 npx playwright test e2e/frontend-demo.spec.ts
```

(Set `PLAYWRIGHT_CHROME_PATH` to a system Chrome if Playwright's own browser is not installed.)

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| The site shows the normal landing page (Sign in / Get started) and the demo buttons fail | `VITE_DEMO_MODE` was not set at build time. Add it and **Redeploy** |
| A 404 when refreshing a deep link | Root Directory is not `frontend`, so `vercel.json`'s rewrite is not applied |
| Build fails at `tsc -b` | Install with `npm ci` (not `npm install`) so versions match the lockfile |
| Demo progress disappeared | It lives in this browser's `localStorage`; private windows and "clear site data" remove it. Use **Reset demo data** to restart deliberately |

The older Render + Neon + Vercel option (real backend, real LangGraph, real database) still exists and is documented in
[FREE_DEMO_DEPLOYMENT.md](FREE_DEMO_DEPLOYMENT.md). It is optional; this page's setup needs none of it.
