# Cosmetic Ingredient Screener

[![Tests](https://github.com/LordZeusIsBack/shiny-invention/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/LordZeusIsBack/shiny-invention/actions/workflows/tests.yml)

A FastAPI backend that turns a photo of a cosmetic label into a structured ingredient list, matches each ingredient to a curated database, and returns the regulatory information held for it, with sources.

The language model has one job: reading the label. Identifying and assessing ingredients is done by deterministic, tested Python and SQLite, so the model is never asked whether an ingredient is safe.

> This is an informational portfolio project. It does not give medical or dermatological advice.

**Contents:** [How it works](#how-it-works) | [Example](#example) | [Quick start](#quick-start) | [Database and Alembic](#database-and-alembic) | [API endpoints](#api-endpoints) | [Matching](#how-matching-works) | [Data](#data) | [Tests](#tests) | [Limitations](#limitations)

## How it works

```mermaid
flowchart LR
    A[Label photo] --> B[Validate image,<br/>strip metadata]
    B --> C[Gemini reads<br/>the label]
    C --> D[Validate and<br/>normalise names]
    D --> E[Match: exact,<br/>alias, fuzzy]
    E --> F[Look up<br/>assessments]
    F --> G[Save and<br/>return JSON]
    H[(SQLite)] --- E
    H --- F
    H --- G
```

Main design choices:

- **The model only transcribes.** Its output is validated against a schema, and the matching rules can be tested without calling it.
- **Missing sections are reported.** Labels often list active ingredients and excipients separately. The model must name every section it sees, and if one comes back empty the result is marked `partial` instead of `success`.
- **Precision before recall.** An uncertain match is returned as `needs_review` with candidates. It is never silently accepted.
- **No data is not good news.** An ingredient without a record is reported as `insufficient_evidence`, never as safe. There is no overall safety score.
- **Photos are not stored.** They are processed in memory, and EXIF data such as GPS location is removed before the image is sent to Gemini.

**Built with:** Python, FastAPI, SQLAlchemy 2, Alembic, SQLite, Pydantic 2, Google Gemini, RapidFuzz, Pillow, pytest, uv

## Example

Three of the eight ingredients returned for a real lotion label, shortened:

| Printed on the label | Identified as | Method | Result |
|---|---|---|---|
| Virana (Vetiveria Zizanioides) Root Extract 10mg | Vetiveria Zizanioides Root Extract | exact | `insufficient_evidence` |
| Phenoxyethanol | Phenoxyethanol | exact | `known`: allowed in the EU up to 1% |
| Body & Hand Lotion Base Q.S. | none | unmatched | `unresolved` |

<details>
<summary>JSON for one ingredient</summary>

```json
{
  "position": 4,
  "original_name": "Phenoxyethanol",
  "normalized_name": "phenoxyethanol",
  "extraction_confidence": 0.95,
  "is_readable": true,
  "ingredient_id": 55,
  "canonical_name": "Phenoxyethanol",
  "category": "preservative",
  "description": "Preservative.",
  "match_method": "exact",
  "match_confidence": 100,
  "review_status": "matched",
  "match_note": null,
  "candidates": [],
  "assessment_status": "known",
  "assessments": [
    {
      "assessment_type": "regulatory_status",
      "assessment_value": "restricted_preservative",
      "assessment_summary": "Permitted as a preservative in the EU up to a maximum concentration of 1% in the ready-for-use preparation.",
      "conditions": { "max_concentration_percent": 1, "product_types": "all" },
      "evidence_level": "regulatory",
      "jurisdiction": "EU",
      "source_name": "Regulation (EC) No 1223/2009, Annex V",
      "source_url": "https://eur-lex.europa.eu/eli/reg/2009/1223/oj",
      "source_date": null,
      "last_verified_at": null,
      "verification_status": "curated_unverified"
    }
  ],
  "sources": [
    {
      "name": "Regulation (EC) No 1223/2009, Annex V",
      "url": "https://eur-lex.europa.eu/eli/reg/2009/1223/oj"
    }
  ]
}
```

</details>

## Quick start

You need Python 3.11 or newer, [uv](https://docs.astral.sh/uv/getting-started/installation/), and a Gemini API key from [Google AI Studio](https://aistudio.google.com/). The key is only needed for screening photos; everything else runs without it.

**1. Get the code and install dependencies**

```bash
git clone https://github.com/LordZeusIsBack/solid-octo-eureka.git
cd solid-octo-eureka
uv sync
```

**2. Add your API key**

```bash
cp .env.example .env
```

Open `.env` and set `GEMINI_API_KEY`. The file is ignored by Git. (`cp` also works in PowerShell.)

**3. Create and fill the database**

```bash
uv run alembic upgrade head
uv run python scripts/seed_db.py
```

**4. Start the server**

```bash
uv run uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000/docs> to try every endpoint in the browser. <http://127.0.0.1:8000/health> should show `"status": "ok"`.

<details>
<summary>Using pip instead of uv</summary>

```bash
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Then run the same commands without `uv run`.

</details>

### Settings

All settings are read from `.env`. The ones you are most likely to change:

| Variable | Default in `.env.example` | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | empty | Required for screening |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Model that reads the label |
| `DATABASE_URL` | `sqlite:///./cosmetic_screener.db` | Database location, relative to the project folder |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated frontend addresses allowed to call the API |
| `MAX_IMAGE_SIZE_MB` | `10` | Upload limit |
| `ADMIN_API_KEY` | empty | Enables the import endpoint when set |

## Database and Alembic

The database file `cosmetic_screener.db` is not in the repository. You create it in two steps, because the structure and the data are kept separately.

**Step 1: create the file and its tables**

```bash
uv run alembic upgrade head
```

Alembic runs the migrations in `alembic/versions/` in order. SQLite creates the file in the project folder if it does not exist. The tables are still empty at this point.

**Step 2: load the ingredient data**

```bash
uv run python scripts/seed_db.py
```

This reads the JSON files in `data/`. On a new database it reports 159 ingredients, 71 aliases and 38 assessments inserted. Both steps are safe to repeat: nothing is duplicated, and screening history is kept.

`uv run python scripts/init_db.py` is an alternative to step 1. It runs the same migrations and then confirms that every table exists.

### Tables

| Table | Contents |
|---|---|
| `ingredients` | Official (INCI) name, category and description |
| `ingredient_aliases` | Other names for the same ingredient |
| `ingredient_assessments` | Regulatory information, each with its source |
| `screening_history` | One row per screened photo |
| `screening_ingredients` | The ingredients found in each screening |
| `alembic_version` | The migration the database is currently on |

### Changing the structure

After editing a model in `app/models/`:

```bash
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

Read the generated file in `alembic/versions/` before running the second command, since autogenerate does not detect every change (a renamed column looks like a drop and an add). Commit the migration with the model change.

| Command | What it does |
|---|---|
| `uv run alembic current` | Show the migration the database is on |
| `uv run alembic history` | List all migrations |
| `uv run alembic check` | Fail if the models and migrations disagree |
| `uv run alembic downgrade -1` | Undo the latest migration. Undoing the initial one deletes all tables and their data |

To start again from nothing, stop the server, delete `cosmetic_screener.db` and repeat both steps. This also deletes the screening history.

## API endpoints

| Method | Path | Use it to |
|---|---|---|
| POST | `/api/v1/screen` | Screen a label photo |
| GET | `/api/v1/screenings` | List past screenings, newest first |
| GET | `/api/v1/screenings/{screening_id}` | Reopen one screening in full |
| GET | `/api/v1/ingredients/search` | Search or browse the ingredient database |
| GET | `/api/v1/ingredients/{ingredient_id}` | See one ingredient with its aliases, assessments and sources |
| POST | `/api/v1/ingredients/import` | Add ingredient data (admin only) |
| GET | `/health` | Check that the database is ready and a Gemini key is set |
| GET | `/` | Show the application name and version |

Only `POST /api/v1/screen` calls Gemini. The examples below use `curl`; in Windows PowerShell, type `curl.exe`.

### Screen a label

```bash
curl -F "file=@label.jpg" -F "product_name=Body Lotion" http://127.0.0.1:8000/api/v1/screen
```

| Form field | Required | Notes |
|---|---|---|
| `file` | yes | JPEG, PNG or WEBP |
| `product_name`, `brand` | no | Replace whatever is read from the label, so leave them out if unknown |

Check these fields in the response, in this order:

1. **`extraction.status`** says how well the label was read: `success`, `partial`, `no_ingredients_found` or `not_an_ingredient_label`. A photo that is not a label still returns HTTP 200.
2. **`ingredients[].review_status`** says whether each name was identified:
   - `matched`: see `canonical_name` and `assessments`.
   - `needs_review`: similar names are listed in `candidates`, but none was accepted.
   - `unmatched`: nothing similar was found.
3. **`ingredients[].assessment_status`** is `known`, `insufficient_evidence`, `needs_review` or `unresolved`.
4. **`evidence_summary.limitations`** and **`disclaimer`** should be shown to users with the result.

### Reopen past screenings

```bash
curl "http://127.0.0.1:8000/api/v1/screenings?limit=20&offset=0"
curl http://127.0.0.1:8000/api/v1/screenings/1
```

The list contains names and counts only. The detail has the same shape as the original screening response, with assessments taken from the current database.

### Look up ingredients

```bash
curl "http://127.0.0.1:8000/api/v1/ingredients/search?name=tartrazine"
curl "http://127.0.0.1:8000/api/v1/ingredients/search?category=preservative&limit=10"
curl http://127.0.0.1:8000/api/v1/ingredients/157
```

`name` matches part of an INCI name, common name or alias, so "tartrazine" finds `CI 19140`. Use the `id` from the search result to get the details.

### Import data

```bash
curl -X POST http://127.0.0.1:8000/api/v1/ingredients/import -H "X-Admin-Key: YOUR_ADMIN_KEY" -H "Content-Type: application/json" -d @additions.json
```

The endpoint is disabled until `ADMIN_API_KEY` is set. The file format is described under [Adding data](#adding-data). Do not call it from a frontend, because that would expose the key.

### Errors

Every error has the same shape:

```json
{ "error": { "code": "validation_error", "message": "file: Field required" } }
```

| Status | Meaning |
|---|---|
| 400 | Empty file |
| 403 | Import disabled, or wrong admin key |
| 404 | Unknown ID or path |
| 405 | Wrong HTTP method |
| 413 | Image too large |
| 415 | Not a JPEG, PNG or WEBP image |
| 422 | Unreadable image, or a missing or invalid field |
| 500 | Unexpected server error |
| 502 | Gemini rejected the request or returned invalid output |
| 503 | Gemini not configured, rate-limited or unavailable |
| 504 | Gemini timed out |

Timestamps are in UTC, for example `2026-12-24T06:19:48Z`.

## How matching works

Names are first normalised: case, spacing, amounts such as `10mg` and `Q.S.`, and Colour Index formats are made consistent. The original text is always kept. Then the first rule that succeeds is used:

1. **Exact:** the name equals an INCI name.
2. **Alias:** the name is a registered synonym, such as `Fragrance` for `Parfum`.
3. **Parentheses:** for `Virana (Vetiveria Zizanioides) Root Extract`, both readings are tried. If they point to two different ingredients, the result is `needs_review`.
4. **Fuzzy:** RapidFuzz compares spelling to catch misread letters.

| Fuzzy score | Result |
|---|---|
| 95 or more | Matched, if it leads the next ingredient by at least 3 points and all numbers are identical |
| 80 to 94.99, or a 95+ match that fails those checks | `needs_review`, with candidates |
| Below 80 | `unmatched` |

The number rule matters because `PEG-40` and `PEG-100` are different substances with nearly identical names. The scorer is `fuzz.ratio`, since partial-match scorers would rate `Benzoate` a perfect match for `Sodium Benzoate`. The thresholds are starting points set in `.env`, not values tuned on a labelled dataset.

## Data

| File | Records | Contents |
|---|---|---|
| `data/ingredients.json` | 159 | INCI names, categories and functions |
| `data/aliases.json` | 71 | Established synonyms only, never look-alike spellings |
| `data/assessments.json` | 38 | EU rules from the annexes of Regulation (EC) No 1223/2009 |

All assessments are marked `curated_unverified`: they summarise the regulation but have not been checked line by line against its current text.

### Adding data

Edit the files in `data/` and run `uv run python scripts/seed_db.py` again. To keep additions separate, put them in one file and import it:

```json
{
  "ingredients": [
    { "inci_name": "Squalene", "category": "emollient", "description": "Emollient." }
  ],
  "aliases": [
    { "alias": "Vitamin B5", "inci_name": "Panthenol", "source": "Common name used on labels" }
  ],
  "assessments": []
}
```

```bash
uv run python scripts/import_ingredients.py --file additions.json
```

Invalid records are reported and skipped. Every assessment must name its source. The allowed categories and fields are defined in `app/schemas/dataset.py`. A running server picks up the changes without a restart.

## Tests

```bash
uv run python -m pytest -q
```

The tests use temporary databases and a stand-in for Gemini, so they need no API key. GitHub Actions runs them on Python 3.11 and 3.14 for every push to `main` and every pull request. It also builds the database from the migrations, checks them against the models and loads the seed data.

To try the full pipeline on your own photo with the real model (needs a key and a seeded database):

```bash
uv run python scripts/test_image.py --image path/to/label.jpg
```

This prints a report of what was read, how each name was matched, and what was found.

## Project structure

```
app/
  api/v1/         HTTP endpoints
  services/       Pipeline: image, Gemini, extraction, matching, assessment
  repositories/   Database queries
  models/         SQLAlchemy tables
  schemas/        Request, response and dataset formats
  core/           Settings, database connection, errors, logging
alembic/          Database migrations
data/             Curated ingredient data (JSON)
scripts/          Database setup, seeding, import and image testing
tests/            Test suite
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `Database is not initialised` | Run both steps under [Database and Alembic](#database-and-alembic) |
| `/health` shows `degraded` | `ingredient_count: 0` means the data is not loaded; `gemini_configured: false` means no key in `.env` |
| `gemini_not_configured` | Set `GEMINI_API_KEY` in `.env` and restart the server |
| `gemini_auth_failed` | The key is wrong or revoked |
| `gemini_model_not_found` | Check `GEMINI_MODEL` against the [list of models](https://ai.google.dev/gemini-api/docs/models) |
| `gemini_rate_limited` | The quota is used up; wait and try again |
| iPhone photo rejected | Convert HEIC to JPEG first |
| Status is `partial`, or many names need review | Retake the photo flat, in good light, with the ingredient list filling the frame |

## Limitations

- Assessments cover EU rules only, and only 38 of the 159 ingredients have one.
- Labels rarely state concentrations, so the API cannot tell whether a product stays within a limit.
- Irritation, allergy and comedogenicity data are not included, because no source that could be cited was available.
- The model can still misread a label or miss an ingredient. Compare important results with the label itself.
- There are no user accounts, so anyone who can reach the API can see all screening history. It is meant to run locally.
