# CallMate

> A multilingual AI phone receptionist. It picks up calls, talks to the caller in their own language, answers from the business's own documents, and hands the operator a transcript, a lead score and a quality report afterwards.

Built with FastAPI, Twilio, the Sarvam AI speech stack, PostgreSQL + pgvector, and a Next.js dashboard.

---

## Table of Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [What happens during a call](#what-happens-during-a-call)
- [Project Structure](#project-structure)
- [Tech Stack](#tech-stack)
- [Setup Guide](#setup-guide)
  - [Prerequisites](#prerequisites)
  - [Option A: Docker Compose](#option-a-docker-compose)
  - [Option B: Local development](#option-b-local-development)
  - [Connecting Twilio](#connecting-twilio)
- [Configuration](#configuration)
- [Dashboard](#dashboard)
- [Lead Scoring](#lead-scoring)
- [RAG Quality Evals](#rag-quality-evals)
- [Browser Demo](#browser-demo)
- [Checks & Tests](#checks--tests)
- [Design Notes & Limitations](#design-notes--limitations)
- [Troubleshooting](#troubleshooting)

---

## Overview

Most small businesses miss calls, or answer the same ten questions all day. CallMate sits on the business's phone number and handles that: it answers inbound calls, can place outbound calls, and holds a real-time voice conversation grounded in the documents and web pages the business uploaded.

Key capabilities:

- **Multilingual voice** - speech recognition detects the caller's language, including code-mixed speech (for example Hinglish), and replies are spoken back in that language.
- **Barge-in** - the caller can interrupt mid-sentence and the agent stops talking immediately.
- **Grounded answers (RAG)** - replies come from the business's own knowledge base (PDFs, single URLs, or a full-site crawl), searched semantically with pgvector.
- **LLM fallback** - `sarvam-m` is the primary model; Groq (`llama-3.3-70b-versatile`) takes over if it fails.
- **Inbound and outbound calls** - Twilio for both, Exotel optional for outbound.
- **Post-call automation** - weighted lead score (`hot` / `warm` / `cold`), background RAG evaluation, and an optional WhatsApp follow-up.
- **Operator dashboard** - manage the knowledge base, read transcripts, work through escalations, and watch RAG quality over time.
- **Public browser demo** - try the agent from a web page with no phone, using your own temporary knowledge.

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│ Phone caller (Twilio / Exotel)        Browser mic (/demo page)       │
│       │                                      │                       │
│       │ POST /incoming-call                  │ WS /demo-stream       │
│       │ WS   /media-stream (µ-law 8 kHz)     │ (PCM audio)           │
└──────────────────────────────────────────────────────────────────────┘
                 ▼                                      ▼
┌──────────────────────────────────────────────────────────────────────┐
│ FastAPI  (backend/main.py)                                           │
│                                                                      │
│ /incoming-call  → twilio_webhook   resolve business, return TwiML    │
│ /media-stream   → twilio_stream    live phone audio                  │
│ /demo-stream    → demo_stream      browser audio + guardrails        │
│ REST routers    → knowledge, conversations, stats, settings_router   │
└──────────────────────────────────────────────────────────────────────┘
                                  ▼
┌──────────────────────────────────────────────────────────────────────┐
│ Voice pipeline  (voice_pipeline.py, one session per call)            │
│                                                                      │
│ audio_codec: µ-law 8 kHz → PCM16 16 kHz                              │
│       ▼                                                              │
│ Sarvam Saaras v3 (ASR)  →  transcript + language / code-mix          │
│       ▼                                                              │
│ rag.py: embed query → pgvector search → build grounded prompt        │
│       ▼                                                              │
│ llm_client: sarvam-m   (fallback: Groq llama-3.3-70b)                │
│       ▼                                                              │
│ Sarvam Bulbul v3 (TTS) → streamed audio to caller                    │
│       (barge-in: asyncio.Event cancels playback)                     │
└──────────────────────────────────────────────────────────────────────┘
                                  ▼
┌──────────────────────────────────────────────────────────────────────┐
│ Post-call  (background tasks)                                        │
│                                                                      │
│ scoring   → hot / warm / cold lead score                             │
│ evals     → LLM-as-Judge RAG quality eval                            │
│ whatsapp  → optional Meta template follow-up                         │
└──────────────────────────────────────────────────────────────────────┘
                                  ▼
┌────────────────────┐   ┌────────────────────┐   ┌────────────────────┐
│ PostgreSQL 16      │   │ Sarvam AI APIs     │   │ HF + Groq          │
│                    │   │                    │   │                    │
│ businesses         │   │ Saaras v3  (ASR)   │   │ HF Inference       │
│ documents · chunks │   │ sarvam-m  (LLM)    │   │ e5-large (1024d)   │
│ conversations      │   │ Bulbul v3  (TTS)   │   │ Groq fallback      │
│ evals · vectors    │   │ DocIntel  (PDF→MD) │   │ llama-3.3-70b      │
└────────────────────┘   └────────────────────┘   └────────────────────┘
                                  ▲
┌──────────────────────────────────────────────────────────────────────┐
│ Next.js dashboard  (frontend/)  ◄── REST ──►  FastAPI                │
│                                                                      │
│ dashboard · calls · escalations · knowledge · evals · settings       │
└──────────────────────────────────────────────────────────────────────┘
```

The backend and frontend are separate apps:

| Component | Description | Stack |
|-----------|-------------|-------|
| **Backend** | Voice pipeline, RAG, outbound calls, REST API | FastAPI, WebSockets, Twilio / Exotel, Sarvam AI, Groq, HuggingFace, PostgreSQL (`asyncpg` + `pgvector`) |
| **Frontend** | Operator control panel | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS |

---

## What happens during a call

1. **Webhook.** Twilio sends `POST /incoming-call`. The backend works out which business owns the dialled number and answers with TwiML that opens a bidirectional Media Stream.
2. **Audio in.** Twilio streams the call to `WS /media-stream` as 8 kHz µ-law. `audio_codec` converts it to 16 kHz PCM16, which is what the ASR expects.
3. **Transcription.** Sarvam Saaras v3 transcribes in real time and reports the detected language.
4. **Retrieval.** Pure greetings/acknowledgements skip the embedding call. Otherwise, the question is embedded with `intfloat/multilingual-e5-large` (1024 dimensions) and matched against the business's chunks in pgvector (`match_chunks`). If no match is found or the best score is weak (`< 0.35`), the LLM rewrites follow-up/pronoun questions into a standalone query using recent turns and retries once.
5. **Reply.** `sarvam-m` writes an answer using the retrieved chunks, the system prompt (persona and tone from Settings) and the conversation so far. Groq is the fallback. If the caller asks for a human/agent/manager (English, Hindi, or Hinglish), the call is escalated and logged to the Escalations queue.
6. **Audio out.** Sarvam Bulbul v3 streams speech back to the caller. If the caller starts talking, an `asyncio.Event` cancels playback straight away (barge-in).
7. **After hang-up.** The transcript is saved, a lead score is computed, a background eval judges how good the retrieval was, and a WhatsApp template message is sent if that is enabled.

Security & ingestion guards built in:
- **Webhook & stream auth:** `/incoming-call` verifies Twilio signatures and issues short-lived HMAC-signed tokens for `WS /media-stream`.
- **Upload & SSRF guards:** PDF uploads validate extension, `%PDF-` magic bytes, and size limits in streaming chunks; URL ingestion and site crawls block private/loopback/link-local IPs across every redirect (up to 5 hops).

Outbound calls follow the same path once the callee picks up; they are started from the dialler on the Calls page.

---

## Project Structure

```
Callmate/
├── backend/
│   ├── main.py                    FastAPI app, lifespan, /health, /keep-warm, /demo static mount
│   ├── config.py                  Pydantic settings (reads .env)
│   ├── database/schema.sql        PostgreSQL + pgvector schema and seed business
│   ├── models/call_state.py       Per-call state dataclass
│   ├── prompts/system_prompt.py   Multilingual receptionist system prompt
│   ├── routers/                   twilio_webhook, twilio_stream, demo_stream, demo_knowledge,
│   │                              knowledge, conversations, stats, settings_router
│   ├── services/                  sarvam_asr, sarvam_tts, sarvam_doc_intel, llm_client,
│   │                              embeddings, rag, md_chunker, audio_codec, language,
│   │                              scoring, evals, call_service, whatsapp, guardrails,
│   │                              voice_pipeline, upload_utils, auth, db
│   ├── tests/                     pytest unit and API tests (test_core.py)
│   └── static/index.html          Browser voice demo UI
│
└── frontend/
    ├── app/
    │   ├── dashboard/             Call volume, resolution rate, open escalations
    │   ├── calls/                 Call history, outbound dialler, [id] transcripts
    │   ├── escalations/           Open escalations queue with callback and resolve actions
    │   ├── knowledge/             PDF upload, single-URL and full-site crawl management
    │   ├── evals/                 RAG relevance and groundedness scores
    │   └── settings/              Persona, tone, phone number, scoring and WhatsApp toggles
    ├── components/                Sidebar, OutboundCallForm, ScoreBadge, StatusBadge,
    │                              StatCard, AlertBanner
    ├── lib/                       api.ts, types.ts, format.ts, __tests__/
    └── vitest.config.mts          Vitest configuration
```

A few files worth knowing before you dig in:

- `services/voice_pipeline.py` is the heart of the system. It ties ASR, RAG, LLM and TTS together for one call.
- `services/rag.py` and `services/md_chunker.py` decide what the agent can "know" and how documents are split.
- `services/guardrails.py` protects the public demo from abuse.
- `prompts/system_prompt.py` is where the receptionist's behaviour is defined.

---

## Tech Stack

| Layer | Technology |
|-------|------------|
| API and orchestration | FastAPI, WebSockets, Pydantic Settings |
| Telephony | Twilio Voice and Media Streams (outbound also supports Exotel) |
| Speech-to-text | Sarvam AI `saaras:v3` |
| LLM | Sarvam AI `sarvam-m`, Groq `llama-3.3-70b-versatile` as fallback |
| Text-to-speech | Sarvam AI `bulbul:v3` |
| Embeddings | HuggingFace Inference API, `intfloat/multilingual-e5-large` (1024-dim) |
| Document parsing | Sarvam Document Intelligence, `pypdf`, `BeautifulSoup` |
| Database | PostgreSQL 16 + `pgvector` via `asyncpg` |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS |
| Tooling | `uv`, ruff, mypy, pytest, Vitest |

---

## Setup Guide

### Prerequisites

- Python 3.10+ and [`uv`](https://docs.astral.sh/uv/)
- Node.js 22+ and `npm`
- PostgreSQL 16 with `pgvector` (or Docker Compose, which sets this up for you)
- API keys:
  - Sarvam AI - `SARVAM_API_KEY` (required)
  - HuggingFace - `HF_TOKEN` (required, used for embeddings)
  - Groq - `GROQ_API_KEY` (optional, fallback LLM)
- For live phone calls: a [Twilio](https://www.twilio.com/) account with a voice-capable number, and a public tunnel such as ngrok so Twilio can reach your machine

You do not need Twilio to try the project. The [browser demo](#browser-demo) works with just the Sarvam and HuggingFace keys.

### Option A: Docker Compose

```bash
cp backend/.env.example backend/.env   # fill in your API keys
docker compose up --build
```

PostgreSQL + `pgvector` is initialised automatically from `backend/database/schema.sql`, which also seeds one business. Look up that business's ID in Postgres and set `NEXT_PUBLIC_BUSINESS_ID` before you build or run the frontend, otherwise the dashboard will not know which business to show.

### Option B: Local development

**1. Database**

Create a PostgreSQL database, enable `pgvector`, then run the schema:

```bash
psql "$DATABASE_URL" -f backend/database/schema.sql
```

**2. Backend**

```bash
cd backend
uv sync
cp .env.example .env   # fill in DATABASE_URL, SARVAM_API_KEY, HF_TOKEN, etc.
uv run uvicorn main:app --reload
```

The API runs on `http://localhost:8000`, and the browser demo is at `http://localhost:8000/demo`.

**3. Frontend**

```bash
cd frontend
npm install
cp .env.example .env.local   # set NEXT_PUBLIC_API_URL and NEXT_PUBLIC_BUSINESS_ID
npm run dev
```

The dashboard is at `http://localhost:3000`.

### Connecting Twilio

1. Expose the backend, for example `ngrok http 8000`, and set `SERVER_HOST` to the public hostname **without** `https://`.
2. In the Twilio Console, open your phone number and set the **Voice webhook** (`HTTP POST`) to `https://<your-public-host>/incoming-call`.
3. Call the number. The webhook returns TwiML that connects the call to `wss://<your-public-host>/media-stream`.

If the call connects but nobody speaks, `SERVER_HOST` is the first thing to check.

---

## Configuration

### Backend (`backend/.env`)

The full list lives in [`backend/.env.example`](backend/.env.example). The ones you will touch most:

| Variable | Purpose |
|----------|---------|
| `SARVAM_API_KEY` | Sarvam ASR, TTS, LLM (`sarvam-m`) and Document Intelligence |
| `HF_TOKEN` | HuggingFace Inference API for `intfloat/multilingual-e5-large` |
| `GROQ_API_KEY` | Optional fallback LLM (`llama-3.3-70b-versatile`) |
| `DATABASE_URL` | PostgreSQL connection string |
| `CALL_PROVIDER` | `twilio` (default) or `exotel` |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` | Twilio credentials and caller ID |
| `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_SID`, `EXOTEL_CALLER_ID`, `EXOTEL_SUBDOMAIN`, `EXOTEL_APP_URL` | Optional Exotel outbound config |
| `SERVER_HOST` | Public hostname (with or without `https://`) used to build the Media Stream `wss://` URL |
| `CORS_ORIGINS` | Comma-separated list of allowed frontend origins |
| `ADMIN_API_KEY` | When set, API requests must carry a matching key (attached server-side by the frontend proxy) |
| `TRUST_PROXY_HEADERS` | Set `true` behind a trusted reverse proxy to honor `X-Forwarded-For` / `X-Forwarded-Proto` |
| `WHATSAPP_ENABLED`, `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_TEMPLATE_NAME`, `WHATSAPP_API_VERSION`, `WHATSAPP_TEMPLATE_LANG` | Optional Meta WhatsApp follow-up |
| `DOC_INTEL_ENABLED`, `EVALS_ENABLED`, `LEAD_SCORING_ENABLED` | Feature toggles |
| `ASR_DEFAULT_LANGUAGE`, `RAG_MIN_SIMILARITY`, `RAG_MAX_CONTEXT_CHARS` | Voice ASR hint and RAG tuning |
| `DEMO_*` | Public demo session length, default business and rate-limit guardrails |

### Frontend (`frontend/.env.local`)

| Variable | Purpose |
|----------|---------|
| `NEXT_PUBLIC_API_URL` | Public URL of the backend, for example `http://localhost:8000` |
| `INTERNAL_API_URL` | Backend URL used by SSR and the `/api/*` proxy (defaults to `NEXT_PUBLIC_API_URL`) |
| `NEXT_PUBLIC_BUSINESS_ID` | UUID of the business the dashboard manages |
| `INTERNAL_API_KEY` | Server-only API key matching `ADMIN_API_KEY` (never exposed to the browser) |

> Browser requests go through the Next.js `/api/*` proxy (`app/api/[...path]/route.ts`), which attaches `INTERNAL_API_KEY` on the server so the admin key is never shipped in client-side JS.

---

## Dashboard

| Page | What it is for |
|------|----------------|
| **Dashboard** | Call volume, resolution rate and open escalations at a glance |
| **Calls** | Full call history, the outbound dialler, and per-call transcripts with lead score |
| **Escalations** | Calls the agent could not resolve. Mark a callback, or resolve it |
| **Knowledge** | Upload PDFs, add a single URL, or crawl a whole site into the knowledge base |
| **Evals** | Relevance and groundedness scores from the background RAG evaluations |
| **Settings** | Persona, tone, business phone number, lead-scoring and WhatsApp toggles |

---

## Lead Scoring

After each call, the transcript is scored into `hot`, `warm` or `cold`. The score is a weighted combination of signals from the conversation, computed in `services/scoring.py`. Operators see it as a badge on the call list and the transcript page.

Turn it off with `LEAD_SCORING_ENABLED=false` or from the Settings page. To change what counts as a good lead, edit the weights in `scoring.py`.

---

## RAG Quality Evals

You will not have labelled test data for a small business, so CallMate uses an **LLM-as-Judge** approach. After a call, a background task asks an LLM to judge whether the chunks retrieved for each question actually supported the answer. Results show up on the Evals page as relevance and groundedness scores.

Things to know:

- It runs in the background, so it never adds delay to a live call.
- A failed eval is logged and ignored. It cannot take down a call.
- Treat the scores as a trend, not a verdict. A drop usually means a missing document or a badly chunked one, which is exactly what you want to notice.
- Switch it off with `EVALS_ENABLED=false`.

---

## Browser Demo

`/demo` is a public page where anyone can talk to the agent from their browser (`WS /demo-stream`). Visitors can upload a **PDF** (up to 8 MB) or ingest a **URL** as ephemeral knowledge: it exists for the session (swept after 60 minutes) and is not added to a real business's knowledge base.

Because it is public, `services/guardrails.py` applies limits to session length and request rate, tunable through the `DEMO_*` variables.

---

## Checks & Tests

```bash
make lint        # ruff check + frontend tsc --noEmit
make typecheck   # mypy + tsc --noEmit
make test        # pytest + vitest
make check       # lint + typecheck + test
```

Backend tests are in `backend/tests/test_core.py`; frontend tests are in `frontend/lib/__tests__/`.

---

## Design Notes & Limitations

- **Embedding latency.** Embeddings come from the HuggingFace Inference API, so every retrieval includes a network round trip. In a voice call this is likely the slowest step. Self-hosting the embedding model on a GPU is the obvious fix if latency matters.
- **Demo guardrails are in memory.** Rate limits and session counters live inside the process. They reset on restart and are not shared across workers, so run a single worker for the demo, or move that state to Redis before scaling out.
- **Free-tier cold starts.** The `/keep-warm` endpoint exists so a scheduler can ping the service and avoid cold starts on hosts that sleep idle apps.
- **Telephony audio is narrow-band.** 8 kHz phone audio is harder to transcribe than studio audio, so expect more errors on noisy lines than in the browser demo.
- **Grounding depends on your documents.** The agent can only answer what the knowledge base contains. Use the Evals page and the transcripts to find gaps, then add documents.

---

## Troubleshooting

| Symptom | Likely cause |
|---------|--------------|
| Call connects but the line is silent | `SERVER_HOST` is wrong or the tunnel is not running |
| Twilio says the webhook failed | Voice webhook is not `POST` to `/incoming-call`, or the tunnel URL changed after restarting ngrok |
| Dashboard is empty | `NEXT_PUBLIC_BUSINESS_ID` does not match a business in the database |
| Dashboard requests return 401 | `ADMIN_API_KEY` is set on the backend but `INTERNAL_API_KEY` on the frontend is missing or different |
| Answers ignore your documents | Document is still processing, `DOC_INTEL_ENABLED` is off for a scanned PDF, or the question is outside the content |
| Browser blocked by CORS | The frontend's origin is missing from `CORS_ORIGINS` |
| Embeddings fail | `HF_TOKEN` is missing or lacks Inference API access |