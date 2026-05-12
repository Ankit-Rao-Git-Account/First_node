# AI-Powered Requirement Studio

Requirement Studio is a FastAPI + Celery application that turns raw client inputs into implementation-ready scope, estimates, workbooks, and proposal drafts.

The workflow accepts uploaded documents, pasted notes, and email-style inputs, then produces:

- Structured requirements
- User stories with acceptance criteria
- Discovery questionnaires for missing scoping details
- Phase-based delivery plans
- Module and feature-level effort estimates
- Resource allocation suggestions
- Risk, ambiguity, and confidence analysis
- Export-ready XLSX, DOCX, PDF, HTML, Markdown, and JSON outputs

## UI

The main application is served at:

```text
http://127.0.0.1:8000/
```

Core UI capabilities:

- Upload or paste raw client requirement input.
- Select project type and current project status before processing.
- Answer discovery questions when scope is unclear.
- Export the discovery questionnaire before answering, so it can be shared with a client.
- Approve extracted requirements and select the tech stack.
- Open Estimation Studio for planning, workbook export, and proposal generation.
- Generate proposal drafts in DOCX, PDF, HTML, or Markdown.

## Demo Note

After each review submission, the app starts a new background job to safely resume the saved LangGraph state.

A brand-new project enters:

```text
parse_document -> triage
```

Review submissions resume from the correct node:

- Discovery answers resume at `merge_discovery_answers`.
- Requirements approval resumes at `apply_requirements_review`.
- Tech stack selection resumes at `apply_tech_stack_review`.

The visible job indicator uses resume-specific labels such as `Discovery answers received`, `Requirements approved`, and `Tech stack selected`, so the UI does not appear to jump back to triage after every submission.

## Run Locally

Install dependencies:

```bash
pip install -r requirements.txt
```

Start the API:

```bash
uvicorn src.api:app --reload
```

Open:

```text
http://127.0.0.1:8000/
```

API docs are available at:

```text
http://127.0.0.1:8000/docs
```

## Docker

Run the full stack with Docker Compose:

```bash
docker compose up -d --build
```

This starts:

- `redis` on `localhost:6379`
- `api` on `http://127.0.0.1:8000/`
- `worker` for background document analysis
- `qdrant` for benchmark/vector-backed estimate guidance

Useful commands:

```bash
docker compose ps
docker compose logs -f api
docker compose logs -f worker
docker compose down
```

The compose stack uses:

- `data/` for local database files
- `storage/` for uploaded files
- `output/` for generated artifacts and debug traces

## API Endpoints

Main endpoints:

- `GET /health`
- `GET /`
- `GET /api/projects`
- `POST /api/projects`
- `POST /api/projects/{id}/files`
- `POST /api/projects/{id}/process`
- `POST /api/projects/sample`
- `POST /api/projects/{id}/review/discovery`
- `POST /api/projects/{id}/review/requirements`
- `POST /api/projects/{id}/review/tech-stack`
- `GET /api/projects/{id}`
- `GET /api/projects/{id}/results`
- `GET /api/projects/{id}/estimation`
- `POST /api/projects/{id}/estimation`
- `GET /api/projects/{id}/estimate.xlsx`
- `GET /api/projects/{id}/estimate.feature-listing.xlsx`
- `POST /api/projects/{id}/proposal.md`
- `POST /api/projects/{id}/proposal.docx`
- `POST /api/projects/{id}/proposal.html`
- `POST /api/projects/{id}/proposal.pdf`
- `GET /api/jobs/{id}`

## Environment

Create and activate a virtual environment:

```bash
python -m venv .venv
```

Windows PowerShell:

```powershell
& .\.venv\Scripts\Activate.ps1
```

The app reads `.env` automatically and supports:

- `DATABASE_URL`
- `LLM_PROVIDER`
- `OPENAI_API_KEY`
- `MODEL_NAME`
- `DOC_PARSER`
- `LLAMAPARSE_API_KEY`
- `REQUIREMENT_STUDIO_DEBUG_TRACE`
- `REQUIREMENT_STUDIO_TRACE_DIR`

OpenAI is required for the active analysis flow:

```bash
LLM_PROVIDER=openai
OPENAI_API_KEY=your_api_key_here
MODEL_NAME=gpt-5-nano
```

## Notes

- File ingestion supports `.txt`, `.md`, `.pdf`, `.docx`, and `.eml`.
- The worker uses a LangGraph workflow with triage, discovery, requirements approval, tech stack selection, architecture, and estimation stages.
- Discovery questions include options, a recommended option, and a recommended assumption for unanswered questions.
- If discovery answers are skipped, the backend can proceed using the recommended assumptions.
- Saved analyses can be exported as estimation workbooks and proposal documents.
- Debug traces are written under `output/debug_traces/{project_id}/{job_id}` when tracing is enabled.

## Tests

Run tests with:

```bash
pytest
```
