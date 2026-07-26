# Aria Browser Demo — Integration & Handoff Notes

_For the agent integrating this voice demo into the portfolio site (vinitkumar.dev)._
_Last updated: 2026-07-26_

---

## 1. What this is

A **browser-based live voice demo** of Aria, a human-like AI phone assistant. A visitor
clicks "Start talking", speaks into their mic, and has a real spoken conversation with Aria,
who answers from a knowledge base. Two modes:

1. **Default** — Aria is the receptionist for *Aaditya Rentals* (a real car-rental business
   whose site was crawled into her knowledge). Ask about vehicles, prices, availability.
2. **Bring your own knowledge** — the visitor pastes any business URL or uploads a PDF;
   Aria ingests it into an **ephemeral, auto-deleted** knowledge base in ~5–15s and they
   talk to *their* Aria. Nothing persists; it's wiped on disconnect (+ a 60-min sweep).

The phone product (Twilio) still exists and is untouched — this demo is a **parallel** path.

**Pipeline:** browser mic → Deepgram Nova-3 (STT) → Claude Haiku 4.5 (+ RAG on Supabase
pgvector, OpenAI embeddings) → ElevenLabs Flash v2.5 (streaming TTS) → browser speaker.

---

## 2. Current quality state (honest)

| Area | State |
|---|---|
| Voice round-trip (mic→STT→LLM→TTS→speaker) | ✅ Works |
| Turn-taking (mic gated to real playback, no echo) | ✅ Good |
| Knowledge answers (pricing, models, etc.) | ✅ Good — quotes real data |
| Bring-your-own-knowledge (ingest → talk → auto-delete) | ✅ Works end-to-end |
| UI (aurora bg, reactive voice orb, chat bubbles) | ✅ Polished, on-brand |
| **Listening reliability** | ⚠️ **KNOWN ISSUE — sometimes misses user speech, needs repeat.** Root cause not yet fixed (mic-gating vs Deepgram endpointing / echo tail). This is the main quality gap to resolve before it's demo-perfect. |
| Latency (first response) | Acceptable (~1s), streaming Claude→TTS. Instrumented but not fully tuned. |
| Public-abuse guardrails | ⚠️ Only a 2-min session cap so far. **Before public exposure add: per-IP rate limit + daily spend kill-switch** (see §6). |

**Bottom line:** the experience is genuinely impressive when it hears you; the one rough edge
is intermittent missed speech. Do not ship publicly until (a) listening reliability is fixed
and (b) the abuse guardrails in §6 are added.

---

## 3. The API surface (what to integrate against)

Backend = FastAPI (`main.py`). All demo routes are already built.

### WebSocket — `/demo-stream`
The core real-time channel. Optional query param `?business_id=<uuid>` (for BYO knowledge;
omit for the default Aaditya persona).

- **Client → server:** binary frames = raw **PCM16, mono, 16 kHz** mic audio.
- **Server → client:**
  - binary frames = raw **PCM16, mono, 16 kHz** TTS audio to play back
  - `{"type":"transcript","role":"user"|"assistant","text":"..."}`
  - `{"type":"status","text":"..."}`
  - `{"type":"ended","reason":"..."}` (e.g. 2-min session limit)

### REST — ephemeral knowledge
- `POST /demo/ingest-url` — body `{"url": "...", "name": "optional"}` → `{business_id, name, status:"processing"}`
- `POST /demo/ingest-pdf` — multipart `file` (+ optional `name`), max 8 MB → same shape
- `GET  /demo/status/{business_id}` → `{status: "processing"|"ready"|"error", chunks: N}`

Flow: POST ingest → poll `/demo/status` until `ready` → open `/demo-stream?business_id=<id>`.

### Reference client
`static/index.html` is the **complete, working browser client** — mic capture + downsample
to 16 kHz, PCM playback via Web Audio, the reactive orb, and the BYO UI. Served at `/demo/`.
Use it as the source of truth for the client-side audio handling (the downsample + playback +
mic-gating logic is the fiddly part; copy it exactly).

---

## 4. How to integrate into the portfolio (options)

**Option A — iframe / standalone subdomain (fastest, recommended first).**
Deploy this backend, serve `static/index.html` at e.g. `demo.vinitkumar.dev`, and either
iframe it or link to it from the Aria case-study page. The demo is fully self-contained.

**Option B — native React component in the portfolio.**
Port the client logic from `static/index.html` into a React component. Point the WebSocket at
the deployed backend (`wss://<backend-host>/demo-stream`). Keep the audio code identical.
More work; only do this if you want it visually inlined in a case-study page.

### Hard requirements for either option
- **HTTPS / WSS.** `getUserMedia` (mic) only works in a secure context. When embedded on the
  HTTPS portfolio, the WebSocket **must** be `wss://` and the backend **must** be served over TLS.
  (localhost is exempt — that's why local testing works over `ws://`.)
- **CORS** is currently locked to `http://localhost:3000` in `main.py`. Update
  `allow_origins` to include the portfolio's real origin before integrating.
- The backend must be **deployed and always-on** — see §5.

---

## 5. Deployment (must happen before it's live)

Currently runs on **laptop + ngrok + free Supabase** — fragile (ngrok/processes die on sleep;
free Supabase auto-pauses after ~7 days). This is fine for local dev, **not** for a public demo.

**Decision already made:** deploy the WebSocket backend as a **small always-on container**
(Fly.io or AWS App Runner), NOT Lambda/API-Gateway WebSocket — real-time bidirectional audio
fights the stateless serverless model. Put TLS in front (Fly gives it; or CloudFront/ACM).

Needs these env vars (see `.env.example`): `ANTHROPIC_API_KEY`, `DEEPGRAM_API_KEY`,
`ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID`, `OPENAI_API_KEY` (embeddings), `SUPABASE_URL`,
`SUPABASE_SERVICE_KEY`. (`TWILIO_*` and `SERVER_HOST` only matter for the phone path.)

Supabase must be a running project with the schema in `database/schema.sql` applied.

---

## 6. Before public exposure — guardrails to add (TODO, not yet built)

The demo calls paid APIs (ElevenLabs, Claude, Deepgram, OpenAI). A public URL without limits
is a cost/abuse risk. Add:
- **Per-IP / per-session rate limit** (e.g. N sessions per IP per day)
- **Global daily spend kill-switch** — disable the demo past a threshold
- Keep the existing 2-min session cap (in `routers/demo_stream.py`, `_SESSION_LIMIT_S`)
- Optionally a lightweight "click to start" is already the gate (no auto-start)

---

## 7. Known issues / open items
- ⚠️ **Listening reliability** — intermittent missed speech (top priority to fix).
- ⚠️ **Guardrails** — only session cap exists (§6).
- Deployment not done — still laptop+ngrok (§5).
- Latency instrumented but not fully tuned.
- CORS locked to localhost (§4).

---

## 8. Repo map (demo-relevant files)
```
main.py                      app + routes + /demo static mount + startup ephemeral sweep
routers/demo_stream.py       /demo-stream WebSocket (browser voice loop, 2-min cap)
routers/demo_knowledge.py    ephemeral BYO knowledge (ingest-url/pdf, status, cleanup)
static/index.html            complete browser client (mic, playback, orb, aurora, BYO UI)
services/deepgram_client.py  STT client (param: encoding/sample_rate; browser=linear16/16k)
services/elevenlabs_client.py TTS streaming (param: output_format; browser=pcm_16000)
services/claude_client.py    streaming Claude responses (prompt-cached, rolling window)
services/rag.py              ingestion (url/pdf/crawl) + retrieval
prompts/system_prompt.py     Aria's voice persona + rules
database/schema.sql          Supabase schema (businesses/documents/chunks/…)
```
Phone path (untouched, for reference): `routers/twilio_webhook.py`, `routers/twilio_stream.py`.
