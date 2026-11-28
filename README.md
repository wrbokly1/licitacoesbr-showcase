# LicitacoesBR — a multi-agent system for public tenders in Brazil

[![tests](https://github.com/wrbokly1/licitacoesbr-showcase/actions/workflows/tests.yml/badge.svg)](https://github.com/wrbokly1/licitacoesbr-showcase/actions/workflows/tests.yml)

A multi-agent system that finds public tenders in Brazil, scores them, reads the tender documents with an LLM, and manages the conversation with suppliers until the bid. I designed and built it, and it runs every day.

> **This repository is a showcase.** It holds a selection of the real source code. Comments, credentials, data and client information were removed, and identifiers tied to the operating company were renamed to `operador`. It does not run on its own, because it needs the private database and the API keys. 🇪🇸 [Versión en español abajo](#español).

## What it does

1. **Scout.** It queries the national procurement portals (PNCP and Compras.gov.br) every few hours.
2. **Filter and score.** Hard filters drop what the company cannot win. A weighted score ranks the rest using six signals: an available supplier, the buyer's track record, no competition, relaunched deserted tenders, recurring purchases and progress toward the monthly goal.
3. **Read the tender.** It downloads the PDFs and ZIPs and extracts the items, quantities, units and requirements. An LLM (DeepSeek) does the reading, and deterministic checks keep what it extracts honest.
4. **Analyze.** It checks whether the company's business codes (CNAE) cover the items, and the profit margin against supplier prices.
5. **Talk to suppliers.** It requests quotes and follows up by email and WhatsApp, then parses the replies.
6. **Watch.** Telegram alerts, a heartbeat watchdog and invariant checks, all fed by structured logs.

```mermaid
flowchart LR
  PNCP[PNCP API] --> S[scout_runner]
  CG[Compras.gov API] --> S
  S -->|score + hard filters| DB[(PostgreSQL / Supabase)]
  DB --> R[edital_reader_runner]
  R -->|PDF/ZIP + LLM extraction| DB
  DB --> A[analyzer_runner]
  A -->|CNAE match, margin| DB
  DB --> C[supplier outreach: email / WhatsApp]
  DB --> W[Next.js dashboard]
  S & R & A --> T[Telegram alerts]
  H[heartbeat_watchdog] --> T
```

## Stack

- **Backend / agents:** Python 3 (standard library first: `urllib`, `smtplib`), scheduled with Windows Task Scheduler.
- **Database:** PostgreSQL on Supabase, accessed through PostgREST.
- **Dashboard:** Next.js 16, React 19, TypeScript, Tailwind CSS 4, Recharts.
- **AI:** DeepSeek (OpenAI-compatible API), with model routing and a fallback.
- **Integrations:** PNCP, Compras.gov.br, Telegram Bot API, SMTP/IMAP, WhatsApp through a CRM.

## Scale of the full project

All counts are measured from the private repository:

- 218 Python modules (agents and runners).
- 214 test files: 205 in Python and 9 in TypeScript.
- A dashboard with 66 pages and 261 API routes.
- 27 PowerShell launchers for the scheduled agents.

## What is in this showcase

| Path | What it is |
|---|---|
| `scripts/scout_runner.py` | Tender discovery, scoring and hard filters |
| `scripts/edital_reader_runner.py` | Document download and LLM item extraction with validation |
| `scripts/analyzer_runner.py` | Viability analysis per tender |
| `scripts/cnae_match.py`, `categoria_canonica.py` | Business-code and product-category matching |
| `scripts/agente_utils.py` | Shared helpers: database access, alerts, locks, parameters |
| `scripts/comprasgov_api.py`, `precos_pncp.py`, `pncp_pdfs.py` | Public API clients |
| `scripts/email_sender.py`, `telegram_notifier_runner.py` | Outbound channels |
| `scripts/heartbeat_watchdog.py`, `observabilidad.py` | Monitoring |
| `scripts/dias_uteis.py`, `modalidades.py`, `esfera_classifier.py` | Domain rules: business days, tender types, government level |
| `scripts/schema.sql` | Base database schema |
| `webapp/lib/*.ts` | Dashboard logic: margin and tax calculations, business days (with tests), LLM client |
| `config.example.json` | The configuration shape, with empty values |
| `scripts/tests/` | 7 regression suites from the private repo for business-code and category matching, plus `run_all.py` |
| `rag/` | A retrieval demo over public tenders: pgvector and Portuguese full-text search, fused and measured in CI ([details](#retrieval-demo-rag)) |
| `Dockerfile`, `.github/workflows/tests.yml` | Continuous integration: every push runs the tests on Python 3.11 and 3.12, the TypeScript tests on Node 22, and the same Python suite inside a Docker container |

## Tests and CI

The domain logic is pure functions, so its tests need no database or API keys. They run on GitHub Actions in three jobs:

- **python:** compiles every module and runs `scripts/tests/run_all.py`.
- **typescript:** runs `webapp/lib/dias-uteis.test.ts`.
- **docker:** builds the image and runs the suite inside it as a non-root user.

To run them locally:

```bash
python scripts/tests/run_all.py
node --experimental-strip-types webapp/lib/dias-uteis.test.ts
docker build -t licitacoesbr-tests . && docker run --rm licitacoesbr-tests
```

Each suite fails when the matching logic breaks. As a control, I forced the business-code match to always accept and the category match to return nothing: 6 of the 7 suites failed. The seventh covers product-sheet detection, which that change does not touch.

## Retrieval demo (RAG)

The production system finds tenders with hard filters and keywords. `rag/` shows the next step: a user asks in plain words ("compra de remédios") and gets the matching tenders, even when the tender uses different words ("aquisição de medicamentos").

- **Data:** 384 real tenders from the public PNCP API (`rag/fetch_corpus.py`). Only public fields are kept.
- **Store:** PostgreSQL with pgvector. Each tender gets a multilingual embedding (`paraphrase-multilingual-mpnet-base-v2`, run locally with fastembed) in an HNSW index, and a Portuguese full-text index.
- **Search:** vector search and full-text search, fused with Reciprocal Rank Fusion. An optional filter narrows the results by state.
- **Answer:** with a `DEEPSEEK_API_KEY`, an LLM writes the answer and cites each tender as `[n]`. Without one, the CLI prints the retrieved tenders.

```bash
export DATABASE_URL=postgresql://...      # Postgres with the vector extension
pip install -r rag/requirements.txt
python rag/rag.py ingest
python rag/rag.py ask "pneus para a frota" --uf SP
```

### How it is measured

`rag/eval.py` runs 14 questions written in other words than the tenders. Each question has a pattern that marks its correct tenders. The CI job `rag` loads the data into a `pgvector/pgvector:pg16` service and measures three modes:

| mode | hit@5 | recall@5 | MRR |
|---|---|---|---|
| full-text | 0.79 | 0.46 | 0.74 |
| vector | 0.86 | 0.50 | 0.66 |
| hybrid | **0.86** | **0.61** | **0.81** |

The job fails if hybrid drops below a floor or below vector-only.

The first CI run caught a real problem: hybrid scored 0.79, below vector-only. Generic words such as "compra" and "manutenção" matched most tenders and pushed the real hits out of the top 5. Full-text search now ignores any term found in more than 5% of the tenders.

**Limits.**
- There are only 14 questions, and both the model and the 5% cutoff were chosen on them. These numbers show the method works; they are not a benchmark.
- The questions are paraphrases on purpose, so the full-text baseline is low by design.
- The correct answers come from patterns, so they carry some noise. For example, a vehicle tender that mentions air conditioning counts as an air-conditioning tender.

## How it was built

I am the architect and the reviewer: I define the design, review every change and verify it against real data before it ships. The code is written with an AI coding assistant (Claude Code).

---

## Español

LicitacoesBR es un sistema multiagente que hace cinco cosas:

1. Busca licitaciones públicas en Brasil (PNCP y Compras.gov.br).
2. Las filtra y las puntúa.
3. Lee los pliegos con IA.
4. Gestiona la conversación con proveedores por email y WhatsApp.
5. Avisa por Telegram.

Este repositorio es una **muestra**: tiene parte del código real, sin comentarios internos, credenciales, datos ni información de clientes. Por eso no corre solo.

El proyecto completo tiene:

- 218 módulos de Python;
- 214 archivos de tests;
- un panel en Next.js con 66 páginas y 261 rutas de API;
- 27 lanzadores de tareas programadas.

En esta muestra, cada cambio que se sube corre los tests solo en GitHub Actions:

- 7 suites de Python, en las versiones 3.11 y 3.12;
- los tests de TypeScript;
- la misma suite de Python dentro de un contenedor Docker.

La carpeta `rag/` tiene una demo de búsqueda con IA sobre 384 licitaciones públicas reales:

- Combina búsqueda por significado (PostgreSQL con pgvector) con búsqueda por palabras en portugués.
- Se mide sola en GitHub Actions con 14 preguntas.
- La búsqueda combinada encuentra la licitación correcta entre las 5 primeras en el 86% de los casos, y la pone más arriba que las otras dos.

Yo diseño la arquitectura, reviso cada cambio y lo verifico con datos reales. El código se escribe con un asistente de IA (Claude Code).

Contacto: [LinkedIn](https://www.linkedin.com/in/wendy-rafael-backley-plana-b3729644/)
