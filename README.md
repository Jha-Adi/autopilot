# AutoPilot

A Selenium browser-automation bot built around the Page Object Model, explicit waits and
retryable flows. It logs in, buys things, scrapes a 1000-book catalogue, fills an awkward
React form, and tells you when any of it changes.

<p align="left">
  <a href="https://github.com/Jha-Adi/autopilot/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Jha-Adi/autopilot/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-blue">
  <img alt="Selenium 4" src="https://img.shields.io/badge/selenium-4.x-43B02A">
  <img alt="tests 620" src="https://img.shields.io/badge/tests-620-brightgreen">
  <img alt="coverage 96%" src="https://img.shields.io/badge/coverage-96%25-brightgreen">
</p>

> New to Selenium or the Page Object Model? [CODEBASE_GUIDE.md](CODEBASE_GUIDE.md) walks
> through the whole codebase from zero: every layer, every file, and why each decision was made.

---

## What it does

| Flow | What it proves |
| ---- | -------------- |
| **`login`** | Logs in to saucedemo and classifies the outcome as success, invalid credentials or locked-out. All three are *results*, not crashes. |
| **`purchase`** | Adds N items, checks out, and **asserts the order confirmation**. Cross-checks the site's subtotal against the sum of the item prices. |
| **`scrape`** | Walks the full books.toscrape catalogue — **1000 books over 50 pages** — extracting title, price, rating and availability, with zero hard-coded sleeps. |
| **`form`** | Fills the demoqa practice form: text fields, radio labels, an autocomplete, a React date picker, checkboxes, a file upload and two dependent react-select dropdowns. Verifies the confirmation modal echoes back what was submitted. |
| **`monitor`** | Re-scrapes, diffs against the last stored snapshot (added / removed / price-changed), and alerts through a pluggable notifier. |

## Quick start

```bash
git clone https://github.com/Jha-Adi/autopilot && cd autopilot
python -m pip install -e ".[dev]"
cp .env.example .env          # saucedemo's public demo credentials

autopilot list-flows
autopilot run --flow scrape --max-pages 2 --export
autopilot report --list
```

`webdriver-manager` fetches a matching chromedriver on first run. No browser binary is
committed and no driver path is hard-coded.

## Architecture

```
                 ┌──────────────────────────────────────────────┐
   CLI ─────────▶│  runner.run_flow()                           │
   scheduler ───▶│  one code path, however it was triggered     │
                 └───────────────────┬──────────────────────────┘
                                     │
                 ┌───────────────────▼──────────────────────────┐
                 │  RunContext                                  │
                 │  run id · JSON logging · driver lifetime     │
                 │  screenshot + page source on failure         │
                 └───────────────────┬──────────────────────────┘
                                     │ driver
        ┌────────────────────────────▼─────────────────────────────┐
        │  flows/     business tasks, wrapped in @retry            │
        │             login · purchase · scrape · form · monitor   │
        └────────────────────────────┬─────────────────────────────┘
                                     │ page objects only
        ┌────────────────────────────▼─────────────────────────────┐
        │  pages/     8 page objects + 2 shared components         │
        │             68 locators, each declared exactly once      │
        │             the ONLY place find_element is allowed       │
        └────────────────────────────┬─────────────────────────────┘
                                     │ WaitHelper
        ┌────────────────────────────▼─────────────────────────────┐
        │  core/      driver factory · explicit waits · retry      │
        │             config · JSON logging · politeness           │
        └────────────────────────────┬─────────────────────────────┘
                                     │ records
        ┌────────────────────────────▼─────────────────────────────┐
        │  storage/   pandas normalise → SQLite → CSV / Excel      │
        │  notify/    Notifier ABC → console · email               │
        └──────────────────────────────────────────────────────────┘
```

Layers only ever call downwards. A flow that reached past a page object to the driver, or a
page object that built its own driver, would fail the build — see
[Enforced conventions](#enforced-conventions).

## Why it is built this way

Three decisions do most of the work. Each is enforced by a test, not by a guideline.

### 1. Page Object Model

**A selector is the least stable thing in a browser test.** When a page changes, exactly one
file should need editing. Putting every locator in one class per page — and forbidding
`find_element` anywhere else — is what makes that true.

The payoff is visible in the flows. `PurchaseFlow.execute` reads as
`add_to_cart → open_cart → checkout → fill_information → finish → confirmation_text`. There
is no CSS in it, so a saucedemo redesign changes `pages/saucedemo.py` and nothing else.

### 2. Explicit waits, never `time.sleep`

A sleep encodes a guess about how long a page takes. It is simultaneously **too slow**
(you padded it) and **too flaky** (one day the page is slower). An explicit wait encodes the
*condition you are actually waiting for* and returns the moment it is true.

So every synchronisation point goes through `core/waits.py`, and `time.sleep` exists in
exactly two modules — retry backoff and rate limiting — **neither of which is waiting for a
page**:

| Module | Why it may sleep |
| ------ | ---------------- |
| `core/retry.py` | Spacing out retry attempts (exponential backoff + jitter). |
| `core/politeness.py` | Rate limiting *our own* requests against a target site. |

Related, and just as important: the implicit wait is pinned to **0** in the driver factory
and validated at config load. Mixing implicit and explicit waits makes timeouts compound
unpredictably — a 10-second explicit wait behind a 10-second implicit wait does not take 10
seconds.

### 3. A failed run is a result, not an exception

`BaseFlow.run()` does not raise when a flow fails. It returns a `FlowResult` with
`status="failed"`, the error, the duration and any partial records — all of which get
persisted next to the successful runs. That is what makes "this scrape has failed every
night for a week" a query rather than an archaeology exercise.

## CLI

```
autopilot run --flow {login,purchase,scrape,form,monitor}
              [--config FILE] [--headless | --no-headless]
              [--max-pages N] [--item-count N]
              [--export] [--output DIR] [--json]

autopilot list-flows
autopilot schedule [--config FILE] [--once]
autopilot report   [--list] [--flow F] [--run-id ID] [--format {csv,xlsx,both}]
```

Exit codes are part of the contract, because a cron job reads them:

| Code | Meaning | What to do |
| ---- | ------- | ---------- |
| `0` | The command succeeded | Nothing |
| `1` | The flow ran but failed | Go look at the site |
| `2` | The command could not run | Go look at your configuration |

## Configuration

`configs/default.yaml` holds everything; every key is validated, so a typo fails the run
instead of being silently ignored. Override any value from the environment:

```bash
AUTOPILOT_BROWSER__HEADLESS=false autopilot run --flow login
AUTOPILOT_WAITS__DEFAULT_TIMEOUT=30 autopilot run --flow scrape
```

Precedence, lowest to highest: **built-in defaults → YAML → `.env` → real environment**.

**Secrets never live in the YAML.** They are read from the environment at *use* time via
`Config.credential()`, so someone running the scraper is never blocked by unconfigured SMTP.

## Output

Every run leaves four things behind:

1. **Structured JSON logs** — one line per step, every line stamped with the run id:
   ```json
   {"timestamp":"2026-08-22T11:52:10.479Z","level":"INFO","logger":"autopilot.flows.scrape",
    "run_id":"a3f9c21b04e7","event":"scrape.page_done","page":3,"books_on_page":20,"books_total":60}
   ```
2. **A SQLite row per run** plus one row per record, so runs can be compared over time.
3. **CSV and a formatted Excel workbook** (frozen header, autofilter, currency format) in
   `reports/`.
4. **On failure: a screenshot *and* the full page source** in
   `artifacts/screenshots/<run-id>/`. A headless failure with no evidence is a failure you
   cannot diagnose, and the failures worth diagnosing are the ones that do not reproduce.

## Scheduling and alerts

```yaml
schedules:
  - name: nightly-catalogue-scrape
    flow: scrape
    trigger: cron
    hour: 2
    minute: 30

  - name: price-monitor
    flow: monitor
    trigger: interval
    hours: 6
```

```bash
autopilot schedule            # start APScheduler
autopilot schedule --once     # run every job now, to prove they are wired up
```

A job that raises is logged and dropped rather than allowed to escape — a scheduler that
silently stops running its nightly scrape is worse than one that never ran it, because
nobody notices.

Alerts go through a `Notifier` ABC (`console`, `email`); adding Slack or Telegram means one
class and one registry line, with no flow changes.

## Testing

```bash
python scripts/check.py          # black + flake8 + mypy + pytest with the coverage gate
pytest -m "not e2e"              # 607 unit tests, no browser, no network
pytest -m e2e                    # 13 live-browser tests, auto-skipped without a browser
```

| | Count | How to check |
| --- | --- | --- |
| Total tests | **620** | `pytest --collect-only -q` |
| Unit tests (mocked WebDriver) | **607** | `pytest -m "not e2e" --collect-only -q` |
| End-to-end tests (real browser) | **13** | `pytest -m e2e --collect-only -q` |
| Line coverage | **96%** | `pytest -m "not e2e" --cov` |
| Flows | **5** | `autopilot list-flows` |
| Page objects (+ shared components) | **8 (+2)** | `pages/` |
| Locators, each declared once | **68** | `tests/unit/test_hardening.py` |
| Catalogue walked by `scrape` | **1000 books / 50 pages** | live pager reports `Page 1 of 50`, 20 cards per page |

All 13 e2e tests pass against the live sites, and the suite was run **five times
consecutively with zero flakes** and zero orphaned browser processes — see
[HARDENING.md](HARDENING.md).

The unit suite passes **with no browser installed and no network access** — an autouse
fixture stubs `webdriver-manager` so an accidental real driver download fails fast instead
of hanging on a socket. The e2e suite skips itself rather than failing when no browser is
present, because telling a developer that 13 tests "failed" for want of Chrome teaches them
to ignore red builds.

### Enforced conventions

`tests/unit/test_conventions.py` turns the rules in `CLAUDE.md` into build failures. The
checks parse the AST rather than grepping, so a docstring that *mentions* `time.sleep` is
not mistaken for a call:

- no `sleep` outside the two allow-listed modules,
- no `find_element` outside `pages/`,
- no `webdriver.Chrome()` outside `core/driver.py`,
- no string literal assigned to a credential-shaped name,
- no automation target outside the approved list,
- a docstring on every module.

A second layer in `tests/unit/test_hardening.py` guards the findings from the
[pre-merge audit](HARDENING.md): the driver cannot be created outside a guaranteed-teardown
path, `driver.get()` cannot be called outside `BasePage.open()` (which is what applies
robots.txt and rate limiting), and no selector may be declared by two page classes.

## Docker

```bash
docker build -t autopilot .
docker run --rm autopilot list-flows
docker run --rm -v "$PWD/reports:/app/reports" autopilot run --flow scrape --max-pages 2 --export
```

Built on a **pinned** `selenium/standalone-chrome` tag so Chrome and chromedriver are
already version-matched, and run as a non-root user.

## Automation ethics

Only sites that publish themselves for automation are targeted: `saucedemo.com`,
`books.toscrape.com`, `demoqa.com`, `quotes.toscrape.com`,
`the-internet.herokuapp.com`. The bot consults `robots.txt` before navigating, rate-limits
itself between page loads, and identifies itself with a contact string. A target outside the
approved list fails a test.

## Project layout

```
src/autopilot/
  core/       config · driver factory · waits · retry · logging · context · politeness · scheduler
  pages/      base · saucedemo · books · demoqa
  flows/      base · login · purchase · scrape · form · monitor
  storage/    models · repository · normalise · exporters
  notify/     base · console · email
  cli.py      argparse entry point
  runner.py   the one path a flow is run through
tests/unit/   607 tests, WebDriver fully mocked
tests/e2e/    13 tests, real headless browser
tests/audit.py  AST helpers the convention guards are built on
configs/      validated YAML
scripts/      check.py — the quality gate CI runs
```

## License

MIT.
