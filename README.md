# Aria Dashboard 🎛️

The web control panel for **[Aria Voice AI](https://github.com/VinitKumar0510-sudo/aria-voice)** — an AI phone receptionist. Manage the knowledge base, review call transcripts, and monitor call stats from one place.

Built with **Next.js 14 (App Router)**, **TypeScript**, and **Tailwind CSS**.

## Features

- 📊 **Dashboard** — at-a-glance call volume and activity metrics
- 📞 **Calls** — browse call history and open full transcripts (`/calls`, `/calls/[id]`)
- 📚 **Knowledge base** — add and manage the documents Aria answers from
- ⚙️ **Settings** — configure the voice agent's runtime behaviour

## Stack

| Layer | Technology |
|-------|------------|
| Framework | Next.js 14 (App Router) |
| Language | TypeScript |
| Styling | Tailwind CSS |
| Data | REST API to the [Aria Voice backend](https://github.com/VinitKumar0510-sudo/aria-voice) |

## Project structure

```
app/
  dashboard/      metrics overview
  calls/          call list + [id] transcript detail
  knowledge/      knowledge base management
  settings/       agent configuration
components/Sidebar.tsx
lib/api.ts        typed API client
lib/types.ts      shared types
```

## Getting started

```bash
npm install
cp .env.example .env.local   # point NEXT_PUBLIC_API_URL at the Aria Voice backend
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

> **Backend:** this dashboard talks to [aria-voice](https://github.com/VinitKumar0510-sudo/aria-voice) (FastAPI · Twilio · Deepgram · ElevenLabs · Claude · Supabase).

---

*Built by [Vinit Kumar](https://github.com/VinitKumar0510-sudo) — AI Engineer, Melbourne.*
