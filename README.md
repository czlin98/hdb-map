# HDB Map

A mobile-first, interactive web map of Singapore's ~10,000 residential HDB blocks. Every block is an
individually rendered marker (no clustering). Hover (desktop) to see a block's address, tap/click to
open its details, search by address to fly to a specific block, color the blocks by year completed,
number of floors, or distance to the nearest MRT, and filter them by town, year completed, floors,
and flat type. Each block's details name its nearest MRT or LRT station and exit, and the map shows
the stations, their exits, and a line from the selected block to its nearest exit. They also show
the median resale price of each flat type over the last 24 months.

**Live:** [hdb-map.vercel.app](https://hdb-map.vercel.app)

> **Status:** v1 is live, plus marker coloring, filtering, the nearest MRT station, and resale
> prices. Block data refreshes automatically on the 1st of each month. The
> [design spec](docs/specs/hdb-map-design.md) describes the app as shipped, and lists the planned
> next iterations (coloring and filtering by resale price, and more).

## How it works

The system is two independent halves that meet at a set of static JSON data files, the **data
contract**. Each half depends only on the contract and can change internally without breaking the
other.

- **Python data pipeline**: fetches HDB Property Information from
  [data.gov.sg](https://data.gov.sg), geocodes each block via the OneMap Search API, finds each
  block's nearest MRT or LRT station from LTA's station exits, works out median resale prices from
  HDB's resale transactions, and writes generated JSON into the repo. Runs monthly in GitHub
  Actions; never at request time.
- **React static SPA** (Vite + TypeScript): at runtime fetches only its own static data files from
  the CDN. No backend, no serverless functions, no third-party API calls from the browser.

```
cron → Actions runs pipeline → commit data → push → Vercel redeploy → CDN → users
```

## Tech stack

- **Frontend:** React 19, Vite, TypeScript, MapLibre GL JS, Shadcn UI (cmdk + Vaul), Tailwind CSS 4,
  Zustand.
- **Basemap:** OpenFreeMap vector tiles (Positron), free, no API key.
- **Pipeline:** Python 3.14, `requests`; `pytest` + `ruff`.
- **Hosting:** Vercel Hobby tier (free, non-commercial).
- **Automation:** GitHub Actions (monthly cron + manual dispatch).

Everything runs on free tiers.

## Repository layout

```
hdb-map/
├─ app/                 # React + Vite + TS static SPA (Vercel project root)
│  ├─ src/              # components, lib, store, types
│  └─ public/data/      # generated data contract, committed by the pipeline
├─ pipeline/            # Python data pipeline (fetch → stations → resale → geocode → transform → export)
├─ .github/workflows/   # pipeline.yml (monthly cron) + ci.yml (lint/typecheck/test)
└─ docs/
   ├─ specs/            # design spec
   └─ plans/            # implementation plans
```

## Running locally

**App** (Node 24), in `app/`:

```sh
npm install
npm run dev            # Vite dev server, using the committed data in public/data/
npm run test -- --run  # Vitest, single pass
```

**Pipeline** (Python 3.14), in `pipeline/`:

```sh
pip install -r requirements-dev.txt
pytest   # offline; all HTTP is mocked
```

The full data refresh runs in GitHub Actions: monthly, or on demand via **Actions → pipeline → Run
workflow**. It geocodes all ~10k blocks (about 1.5 hours) with the free
[OneMap](https://www.onemap.gov.sg) account stored in the `ONEMAP_EMAIL` and `ONEMAP_PASSWORD`
repository secrets. See [`CLAUDE.md`](CLAUDE.md) for the full command list.

## Documentation

- [Design Spec](docs/specs/hdb-map-design.md): the authoritative description of the app as shipped
- [Frontend Implementation Plan](docs/plans/hdb-map-frontend.md) and
  [Data Pipeline Implementation Plan](docs/plans/hdb-map-pipeline.md): the original task-by-task
  build record, each with a "Post-implementation deltas" section for later changes
- [Marker Coloring Implementation Plan](docs/plans/hdb-map-marker-coloring.md),
  [Filtering Implementation Plan](docs/plans/hdb-map-filtering.md), and
  [Nearest MRT Station Implementation Plan](docs/plans/hdb-map-mrt-distance.md): the task-by-task
  build records for marker coloring, filtering, and the nearest MRT station

## Data & attribution

- **Basemap:** © OpenStreetMap contributors, via OpenFreeMap.
- **Block data and resale prices:** HDB / data.gov.sg, under the Singapore Open Data Licence.
- **Geocoding and station line codes:** OneMap / SLA.
- **MRT and LRT station exits:** LTA / data.gov.sg, under the Singapore Open Data Licence.

## License

Code is licensed under the [MIT License](LICENSE). HDB, LTA, and OneMap data is subject to its
providers' respective terms (see above).
