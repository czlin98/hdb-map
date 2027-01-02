# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this
repository.

## What this is

An interactive web map of Singapore's ~10,000 residential HDB blocks. Every block is an individually
rendered marker (no clustering). The system is **two independent halves that meet at a set of static
JSON files, the data contract** (`app/public/data/`). Each half depends only on the contract and can
change internally without breaking the other:

- **`pipeline/`**: Python. Fetches HDB Property Information from data.gov.sg, geocodes each block
  via the OneMap API, finds each block's nearest MRT or LRT station from LTA's station exits, works
  out median resale prices from HDB's resale transactions, and _writes_ the contract JSON into
  `app/public/data/`. Runs monthly in GitHub Actions, never at request time.
- **`app/`**: React 19 + Vite + TypeScript static SPA. At runtime _reads_ only those static files
  from the CDN. No backend, no serverless functions, no third-party API calls from the browser.

Data flow: `cron → Actions runs pipeline → commits data → Vercel redeploy → CDN → users`.

The two halves have separate toolchains and separate CI jobs; `cd` into the relevant directory
before running commands.

## Commands

**Frontend** (run in `app/`):

- `npm run dev`: Vite dev server
- `npm run build`: `tsc -b && vite build` (type-check then bundle)
- `npm run lint`: ESLint
- `npm run format`: Prettier write; `npm run format:check` verifies without writing (matches CI)
- `npm run test`: Vitest (watch); `npm run test -- --run` for a single CI-style pass
- Single test file: `npx vitest run src/lib/search.test.ts`
- Type-check only (matches CI): `npx tsc --noEmit`

**Pipeline** (run in `pipeline/`; requires Python 3.14):

- `pip install -r requirements-dev.txt`
- `pytest`: all tests; `pytest tests/test_transform.py` for one file; `pytest -k geocode` to filter
- `ruff check src tests`: lint; `ruff format src tests` formats, `ruff format --check src tests`
  verifies (matches CI)
- `python src/run.py`: the full pipeline against the live APIs. Requires `ONEMAP_EMAIL` /
  `ONEMAP_PASSWORD` env vars, geocodes all ~10k blocks (~1.5 h), and overwrites the contract in
  `app/public/data/`. Prefer a manual dispatch of the `pipeline` workflow, which commits the result.

CI (`.github/workflows/ci.yml`) runs both jobs on every PR: ruff check + ruff format check + pytest
for the pipeline; format:check + tsc + lint + build + vitest for the frontend.

## The data contract (`app/public/data/`)

This is the interface between the two halves. `export.py` writes it and `app/src/types/contract.ts`
types it. **Keep these two in sync when changing any field.** Files:

- `index.geojson`: one Point `Feature` per block, with lightweight properties (`id`, `blk_no`,
  `street`/`street_full`, `postal`, `town`) plus the values that coloring and filtering read, since
  both need every block at once: `year_completed` and `max_floor_lvl` (mirrored from the shard), and
  `sold_types`/`rental_types` (the keys of the shard's unit counts, always present, possibly empty),
  and `station_distance` (whole metres to the nearest station exit, the distance of the shard's
  first `nearest_stations` entry). Loaded whole at startup; drives the map and the search index.
  Written compact, one block per line, coordinates rounded to 6 decimals (`export.py`).
- `block-details/{town_slug}.json`: heavy per-block detail (unit counts, year, floors,
  `resale_by_type`: median price, median price per square foot, and number of sales over the last 24
  months by sold flat type, always present, possibly empty, and `nearest_stations`: the nearest
  station, then up to two more within 1 km, MRT before LRT, each with id, name, line codes, exit,
  distance) **sharded by town** and keyed by block `id`. Lazy-loaded one shard at a time and cached
  (`createGetBlockDetail` in `app/src/lib/data.ts`). A shard is written for _every_ town, even empty
  ones.
- `stations.geojson`: one Point per station (`kind: "station"`: id, name, line codes; placed at the
  mean of its exits) and one per exit point (`kind: "exit"`: station id, exit name). An exit name
  can have several points, one per entrance. Loaded at startup beside the index but not required by
  it.
- `towns.json`: town → slug → code mapping. `towns.json` also lives at `pipeline/towns.json` as the
  pipeline's input; the app copy is generated.
- `meta.json`: `data_accessed`, the Singapore-time date of the last successful run. Rewritten on
  every run, so each monthly run commits even when the data is unchanged.

**Block `id`** is the join key across everything: `slugify("{blk_no} {street}")` using the
_abbreviated_ street (`make_id` in `pipeline/src/config.py`). It is the GeoJSON feature id and the
detail-shard key. Outputs are written deterministically (id-sorted, stable key order) so monthly
diffs stay minimal.

## Pipeline internals

`run.py` orchestrates six stages: `fetch → stations → resale → geocode → transform → export`. It is
**fail-fast**: token auth, town loading, fetching, and the stations and resale stages all happen
_before_ any file is written, and an unknown town code in `transform` raises rather than writing
partial output, so a failed run never corrupts the committed contract. Per-block problems are
non-fatal instead: a geocode failure (including a match with unusable coordinates), or a block that
`transform` skips for a missing year, floor count, or unit total, is left out and written to
`pipeline/failed_blocks.csv` (committed alongside the data) with its reason. The block-count guard
caps them: a full run that would write fewer than `MIN_BLOCK_RATIO` (99%) of the live blocks aborts
before any write. After the write, `summarize.py` compares the data with what was there before; the
workflow (which sets `RUN_SUMMARY_PATH`) puts that summary in the data commit's message and on the
run page. A summary failure only logs a warning. Street abbreviations (`AVE`→`AVENUE`, etc.) are
expanded via whole-token matching in `config.py`.

The stations stage (`stations.py`) reads LTA's exit dataset from data.gov.sg, merges shared MRT/LRT
stops into one station, and looks up each station's line codes on OneMap, keeping only codes whose
prefix is in `OPEN_LINES` (`config.py`). A station with no open code on OneMap keeps its codes from
the live `stations.geojson`, with a warning; if it has none there either, the run fails. A station
guard like the block guard (`MIN_STATION_RATIO`) runs before geocoding. `transform` gives each block
its station list (`nearest_stations` in `stations.py`): each station is measured to its nearest exit
by straight-line (haversine) distance; the nearest comes first, then up to `MAX_STATIONS - 1` more
within `NEARBY_RADIUS_M`, MRT before LRT. `LRT_LINES` (`config.py`) decides which stations are
LRT-only and must agree with `isLrtOnly` in `app/src/lib/lines.ts`.

The resale stage (`resale.py`) reads HDB's Resale Flat Prices dataset from data.gov.sg and joins it
to blocks by `make_id`, with no geocoding. It keeps the `RESALE_WINDOW_MONTHS` ending at the
dataset's newest month (not the run date, so the same input gives the same output) and takes medians
per block and flat type, never per block: most blocks mix types that sell for very different
amounts. Two guards run before geocoding: `MIN_RESALE_MATCH_RATIO` (sales that match a block) and
`MIN_RESALE_SALES_RATIO` (sales against the live shards' counts). The run summary only counts the
blocks whose prices changed, since the window moves every month.

## Frontend internals

`App.tsx` loads `index.geojson` + `towns.json` once, builds the search index and the cached
detail-loader with `useMemo`, and holds the loading/ready/error state. Block selection lives in a
small Zustand store (`store/selection.ts`, `selectedId` + `selectedTown`); the town is needed to
pick the right detail shard. Layout is mobile-first: a Vaul drawer with snap points on mobile vs. a
side panel on desktop (`useIsDesktop`, 768px breakpoint), and the map fly-to is offset to keep the
selected marker visible above the sheet. Basemap is OpenFreeMap (Positron) vector tiles via MapLibre
GL, free, no API key.

Stations: `App` loads `stations.geojson` in its own effect, outside the index's `Promise.all`, so a
failed load only loses the stations. `MapView` adds a `stations` source with station and exit layers
(station chips are canvas images from `lib/station-chips.ts`, colored by `lib/lines.ts`, which must
stay in step with `OPEN_LINES`), and a `nearest-exit` source for the selected block's highlight.
`App` finds that exit from the shard (`nearestExitPoint` in `lib/data.ts`); the detail loader caches
each shard's promise, so the panel and the highlight share one request. The panel's station rows are
toggle buttons that choose which station `App` highlights, or none; the choice resets to the nearest
on each new selection, while "off" lasts for the visit. None of the station layers are hover or tap
targets.

Resale prices: the panel's `UnitsTable` (in `DetailsPanel.tsx`) draws both the Sold table, with
prices from the shard, and the Rental table, with units only. Their column widths are tied so the
units line up.

Marker coloring: `lib/coloring.ts` is the single definition of the bands (edges, labels, colors) and
derives the MapLibre `step` expression, the band lookup, and the legend counts from it. The active
mode lives in its own Zustand store (`store/color.ts`, not persisted). `ColorControl` (the desktop
menu), `ColorModeRow` (its mobile counterpart, in the options sheet), `ColorLegend` (bottom-left),
and the details panel's band swatch read the store; `MapView` gets the mode as a prop and swaps
`circle-color` with `setPaintProperty`. A scale can carry a legend `note` (shown from an info
button) and `lowestOnTop` (MRT distance, whose nearest band is darkest).

Filtering: `lib/filtering.ts` is the single definition of a filter (the predicate, the MapLibre
filter expression, the data limits, and the active count), and a test checks that the expression and
the predicate agree. The filters live in `store/filters.ts` (not persisted). `App` derives the
visible blocks once and hands them to `ColorLegend` and the block count; `MapView` gets the filters
as a prop and sets one expression on `blocks-circles` and `blocks-labels`, leaving the highlight
layers exempt so a searched block still shows. The filter list (`FilterFields`) sits in a non-modal
popover on desktop (`FiltersControl`, in a row with `ColorControl` under the search box) and in a
second Vaul sheet on mobile (`MapOptionsControl`, one button for both Color and Filters). Only one
mobile sheet is open at a time.

## Code style

- **Comments explain _why_, not _what_.** See [Code comments](#code-comments) below; match the
  surrounding file's density and idiom.
- **Avoid em dashes** in code comments, commit messages, Markdown, and user-facing copy. Use commas,
  colons, or parentheses instead.
- **Line length is 100 columns.** Prettier wraps TS/JS code and the maintained Markdown
  (`CLAUDE.md`, `README.md`), and ruff checks Python, comments included. Prettier never wraps or
  flags comments, so keep TS/JS and CSS comments within 100 columns yourself. The `docs/specs` and
  `docs/plans` design docs are frozen artifacts full of illustrative embedded code, so they are
  exempt from the formatter (`.prettierignore`); leave their formatting as-is.

### Code comments

A comment earns its place only by saying something the code can't. Write one for:

- **A reason:** why this approach, when a simpler-looking one would be wrong.
- **A workaround:** name the library and the behaviour it works around.
- **A coupling:** a constraint shared with another place; name that place.
- **A surprise:** external data or code behaving in a way a careful reader wouldn't expect.
- **A magic number:** where it comes from or what breaks if it changes.

Don't write a comment that:

- restates the code, or explains a name that should be renamed instead;
- records what the code used to do or why it changed, which belongs in the commit message (a test
  may name the regression it guards);
- states a guessed reason as fact; if you can't confirm why, ask, or flag it in the PR;
- keeps dead code or an untracked TODO; delete the code, and link a TODO to an issue.

Form:

- One line by default, at most three. If it needs more, simplify the code or move the detail to the
  PR description.
- Put a comment above the line it explains; keep trailing comments to a few words, such as a unit.
- Docstrings and JSDoc only where the contract isn't clear from the name and signature.
- When a change makes a comment wrong, fix or delete it in the same change.

## Git & PR conventions

- **Commits** follow [Conventional Commits](https://www.conventionalcommits.org) with a scope:
  `type(scope): summary`, e.g. `feat(app):`, `fix(app):`, `style(app):`, `ci(app):`. Use `app` for
  frontend work and `pipeline` for the data pipeline. Keep the summary imperative and lower-case.
- **Do not add a Claude `Co-Authored-By` trailer** to commit messages.
- **Branch, don't commit to `main`.** Work on `feat/*` or `fix/*` branches and merge to `main` via
  pull request (`main` is the default/protected branch).
- CI must be green before merge; see the CI job described under Commands.

## Docs

`docs/specs/hdb-map-design.md` (design spec) is the authoritative description of current behavior
and its design decisions. `docs/plans/` holds the frozen implementation plans: frontend and pipeline
for v1, whose "Post-implementation deltas" sections are closed, and one per later feature (marker
coloring, filtering). Where a plan and the spec disagree, the spec is right.

- **Keep the spec in sync.** When a change alters behavior the spec describes, update the spec in
  the same PR. Don't add new deltas to the plans.
- **Describe behavior and reasons, not tuning values.** Leave numbers that change often (pixel
  sizes, zoom levels, result caps) to the code, so the spec doesn't go stale on every tweak.
