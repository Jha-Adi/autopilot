# AutoPilot — The Complete Beginner's Guide to This Codebase

> **Who this is for:** someone who has never used Selenium, never seen the Page Object
> Model, and is not sure what a "fixture" or a "context manager" is. Everything is
> explained from zero. Read it top to bottom once, then use it as a reference.
>
> **What this covers:** every folder, every file, every layer, the exact order in which
> code runs, why each design decision was made, and how to change things safely.

---

## Table of Contents

1. [What this project actually does](#1-what-this-project-actually-does)
2. [The tech stack, explained from zero](#2-the-tech-stack-explained-from-zero)
3. [Glossary — every term you will meet](#3-glossary--every-term-you-will-meet)
4. [The folder structure, file by file](#4-the-folder-structure-file-by-file)
5. [The architecture: five layers and one rule](#5-the-architecture-five-layers-and-one-rule)
6. [Full execution trace: what happens when you press Enter](#6-full-execution-trace-what-happens-when-you-press-enter)
7. [Deep dive: the core layer](#7-deep-dive-the-core-layer)
8. [Deep dive: the pages layer](#8-deep-dive-the-pages-layer)
9. [Deep dive: the flows layer](#9-deep-dive-the-flows-layer)
10. [Deep dive: the storage layer](#10-deep-dive-the-storage-layer)
11. [Deep dive: the notify layer](#11-deep-dive-the-notify-layer)
12. [The entry points: cli.py and runner.py](#12-the-entry-points-clipy-and-runnerpy)
13. [The configuration system](#13-the-configuration-system)
14. [The data lifecycle: from a web page to an Excel file](#14-the-data-lifecycle-from-a-web-page-to-an-excel-file)
15. [The five flows, step by step](#15-the-five-flows-step-by-step)
16. [The rules of this codebase, and how they are enforced](#16-the-rules-of-this-codebase-and-how-they-are-enforced)
17. [Testing, explained](#17-testing-explained)
18. [Running it yourself](#18-running-it-yourself)
19. [How to extend it](#19-how-to-extend-it)
20. [Troubleshooting](#20-troubleshooting)
21. [A suggested reading order](#21-a-suggested-reading-order)

---

## 1. What this project actually does

AutoPilot is a **browser robot**. You run one command in a terminal, and a real Chrome
browser opens (invisibly, by default), goes to a website, clicks things, types things,
reads things off the page, and writes what it found into a database and a spreadsheet.

It can do five different jobs, called **flows**:

| Flow | In plain English |
| ---- | ---------------- |
| `login` | Go to a demo shop, type a username and password, press Login, and report what happened: did it work, was the password wrong, or was the account locked? |
| `purchase` | Log in, put 3 items in the shopping cart, go through checkout, and **check that the order confirmation actually appeared**. Also verifies the site's maths: does the subtotal equal the sum of the item prices? |
| `scrape` | Walk through a 50-page online bookshop, page by page, and copy down every book's title, price, star rating and stock status. 1000 books total. |
| `form` | Fill in a deliberately awkward web form — text boxes, radio buttons, an autocomplete, a calendar widget, checkboxes, a file upload, two linked dropdowns — press Submit, then read the confirmation popup and check it echoed back exactly what was typed. |
| `monitor` | Re-run the scrape, compare against **last time's** results, and work out what changed: which books are new, which disappeared, which changed price. Then send an alert. |

### Why does this project exist?

It is a portfolio / demonstration project. It exists to prove that the author can write
browser automation the way a professional team would, rather than the way a beginner
would. Almost every design decision in the codebase is a reaction to a specific way that
naive browser automation goes wrong. Those reactions are explained throughout this guide —
they are the most valuable thing to learn here.

### The sites it automates

It only touches websites **published specifically to be automated**:

- `saucedemo.com` — a fake shop by Sauce Labs, with documented test accounts
- `books.toscrape.com` — a fake bookshop published for practising scraping
- `demoqa.com` — a practice-form playground
- `quotes.toscrape.com`, `the-internet.herokuapp.com` — other practice sandboxes

Automating a site that has not invited it is both rude and often against the site's terms.
This codebase has a **test that fails the build** if a URL outside that list appears in the
source. See [section 16](#16-the-rules-of-this-codebase-and-how-they-are-enforced).

---

## 2. The tech stack, explained from zero

Every technology used, what problem it solves, and where it appears here.

### Python 3.11+

The programming language. 3.11 or newer is required because the code uses modern syntax
like `str | None` ("a string, or nothing") instead of the older `Optional[str]`.

### Selenium 4 — the core library

Selenium controls a **real web browser** from code. When you write
`driver.get("https://example.com")`, an actual Chrome navigates there.

It works in three pieces:

```
  Your Python code
        |   sends commands like "click the element with id=login-button"
        v
  chromedriver.exe          <- a small program that speaks both languages
        |   translates into browser-control instructions
        v
  Chrome browser            <- the real thing, rendering the real page
```

- **WebDriver** — the Python object representing the browser session. Created in exactly
  one place here: `core/driver.py`.
- **chromedriver** — the middleman program. You never download it by hand;
  `webdriver-manager` fetches the matching version automatically.
- **WebElement** — a Python object representing one thing on the page (a button, a
  paragraph, an input box).

### webdriver-manager

Downloads the correct `chromedriver` for whatever Chrome version you have, and caches it.
Without it you would update the driver by hand every time Chrome auto-updates — the single
most common source of "it worked yesterday" in browser automation.

Used in `core/driver.py`, lazily imported so that merely importing the module never touches
the network.

### pandas

A data library. Its central object is the **DataFrame** — essentially a spreadsheet in
memory: rows, named columns, one type per column.

Used to turn the messy list of dictionaries a flow produces into a properly typed table
before writing it out. See `storage/normalise.py`.

### SQLAlchemy 2.x + SQLite

- **SQLite** is a database that lives in a single file (`autopilot.db`). No server to
  install, no configuration.
- **SQLAlchemy** is an **ORM** — Object-Relational Mapper. You work with Python classes
  (`Run`, `Record`) instead of writing raw SQL. `session.add(run); session.commit()`
  generates the `INSERT` for you.

See `storage/models.py` and `storage/repository.py`.

### APScheduler

"Advanced Python Scheduler". Runs functions on a timetable — like `cron` on Linux or Task
Scheduler on Windows, but inside your Python process. This is what makes "scrape the
catalogue every night at 02:30" possible. See `core/scheduler.py`.

### PyYAML + python-dotenv

- **YAML** is a human-friendly config format (indentation-based, no braces). All tunable
  settings live in `configs/default.yaml`.
- **python-dotenv** reads a `.env` file and loads it as environment variables. This is how
  **secrets** get in without ever being written into a file that goes into git.

### openpyxl

Writes `.xlsx` Excel files, and — importantly here — *formats* them: bold headers, frozen
top row, autofilter, currency number format. See `storage/exporters.py`.

### pytest, pytest-mock, pytest-cov

The testing toolchain.

- **pytest** runs the tests.
- **pytest-mock** provides the `mocker` fixture, which replaces a real object with a fake
  one. This is how 610 tests run **without ever opening a browser**.
- **pytest-cov** measures **coverage** — what percentage of the source the tests actually
  execute. This project sits at 96%.

### black, flake8, mypy

Code-quality tools, all run by `scripts/check.py`:

- **black** — an automatic formatter. Rewrites code into one canonical style so nobody
  argues about spacing.
- **flake8** — a linter. Flags unused imports, undefined names, long lines.
- **mypy** — a **type checker**. Python lets you annotate types
  (`def price(text: str) -> float:`), and mypy verifies you never break your own promises.
  Catches a whole class of bug before the code ever runs.

### Docker

Packages the application plus a matching Chrome and chromedriver into one image, so it runs
identically anywhere. See `Dockerfile`.

---

## 3. Glossary — every term you will meet

Skim now; come back when a word confuses you.

| Term | Meaning |
| ---- | ------- |
| **Locator** | A pair telling Selenium how to find something: `(By.ID, "login-button")` means "the element whose HTML id is login-button". Others: `By.CLASS_NAME`, `By.CSS_SELECTOR`, `By.TAG_NAME`. |
| **Selector** | The string half of a locator — `"login-button"`, `"article.product_pod"`. |
| **CSS selector** | A pattern language for finding HTML elements. `article.product_pod` = "an `<article>` tag with class `product_pod`". `h3 > a` = "an `<a>` that is a direct child of an `<h3>`". |
| **DOM** | Document Object Model — the browser's in-memory tree of the page's HTML. "Present in the DOM" means it exists; it might still be invisible. |
| **Explicit wait** | Repeatedly asking "is this true yet?" until it is, or until a timeout. The correct way to synchronise with a browser. |
| **Implicit wait** | A global setting telling Selenium to keep retrying every lookup for N seconds. **Deliberately pinned to 0 here** — mixing it with explicit waits makes timeouts compound unpredictably. |
| **Stale element** | You grabbed a reference to an element, then the page re-rendered and replaced it. Your reference now points at something detached from the page. Selenium raises `StaleElementReferenceException`. |
| **Headless** | The browser runs with no visible window. Faster, and required on servers with no screen. |
| **Page Object Model (POM)** | A design pattern: one Python class per web page, holding all that page's locators and actions. |
| **Flow** | This project's word for a multi-step business task (log in, buy things, scrape). |
| **Run** | One execution of one flow. Each gets a unique 12-character `run_id`. |
| **Record** | One row of data a flow produced — one book, one purchased product. |
| **Metrics** | Scalar summary numbers about a run: how many pages, min/max price, whether the subtotal matched. |
| **Context manager** | A Python object used with `with ...:` that guarantees cleanup runs when the block exits, **even if an exception is thrown**. This is how the browser is guaranteed to close. |
| **Decorator** | A function that wraps another to add behaviour, written as `@name` above a `def`. `@retry(...)` wraps a function so it re-runs on failure. |
| **ABC / Abstract Base Class** | A class that cannot be instantiated directly and defines methods subclasses *must* implement. `BasePage` and `BaseFlow` are ABCs. |
| **Dataclass** | A class where you declare the fields and Python writes the constructor boilerplate. Used heavily for config and records. |
| **Frozen dataclass** | An immutable dataclass — fields cannot change after creation. All config objects are frozen, so settings cannot be mutated mid-run. |
| **Mock** | A fake stand-in used in tests. A mock WebDriver records what was called on it without opening a browser. |
| **Fixture** | A pytest helper that prepares what a test needs (a fake driver, a temp database) and cleans up afterwards. |
| **AST** | Abstract Syntax Tree — the parsed structure of source code. The convention tests parse the AST rather than searching text, so a rule *mentioned* in a comment does not trigger a false alarm. |
| **Registry** | A dictionary mapping names to classes, so you can look up a flow by the string `"scrape"`. See `FLOWS` in `flows/base.py`. |
| **robots.txt** | A file at a website's root telling automated programs which paths they may fetch. Respecting it is basic bot etiquette. |
| **Exponential backoff** | Retry strategy: wait 0.5s, then 1s, then 2s, then 4s — rather than hammering immediately. |
| **Jitter** | A small random amount added to a backoff delay, so several retrying jobs do not collide on the same schedule forever. |

---

## 4. The folder structure, file by file

```
Pro1/
├── BUILD_PROMPTS.md        The prompts used to generate this project (meta; not code)
└── autopilot/              <- THE ACTUAL PROJECT
    │
    ├── README.md           Public-facing overview (assumes you know the stack)
    ├── CLAUDE.md           The binding RULES of the codebase. Read this second.
    ├── SPEC.md             The original specification
    ├── TASKS.md            The build checklist
    ├── HARDENING.md        A senior-review audit: bugs found and how they were fixed
    ├── CODEBASE_GUIDE.md   <- YOU ARE HERE
    │
    ├── pyproject.toml      Package definition: name, dependencies, CLI entry point
    ├── requirements.txt    Runtime dependencies
    ├── requirements-dev.txt Dev/test dependencies
    ├── pytest.ini          Test runner settings and custom markers
    ├── mypy.ini            Type-checker settings
    ├── setup.cfg           flake8 settings
    ├── Dockerfile          Container image definition
    ├── .env                YOUR secrets (gitignored — never committed)
    ├── .env.example        Template showing which secrets are needed
    ├── autopilot.db        The SQLite database (created on first run)
    │
    ├── configs/
    │   └── default.yaml    Every tunable setting
    │
    ├── scripts/
    │   └── check.py        The quality gate: black + flake8 + mypy + pytest
    │
    ├── artifacts/
    │   ├── screenshots/    Failure evidence, one folder per run_id
    │   └── downloads/      Where the browser saves downloaded files
    │
    ├── reports/            Generated CSV and Excel exports
    │
    ├── .github/workflows/
    │   └── ci.yml          Continuous Integration — runs the gate on every push
    │
    ├── src/autopilot/      <- ALL THE SOURCE CODE
    │   │
    │   ├── __init__.py     Package marker + version number
    │   ├── __main__.py     Enables `python -m autopilot`
    │   ├── cli.py          Command-line argument parsing (341 lines)
    │   ├── runner.py       The ONE path a flow is run through (102 lines)
    │   ├── py.typed        Marker saying "this package has type hints"
    │   │
    │   ├── core/           Infrastructure — no business logic here
    │   │   ├── config.py       Layered configuration + validation (545 lines)
    │   │   ├── exceptions.py   The error hierarchy (83 lines)
    │   │   ├── logging.py      Structured JSON logging (245 lines)
    │   │   ├── driver.py       The ONLY place a browser is created (281 lines)
    │   │   ├── waits.py        The ONLY place a wait is constructed (364 lines)
    │   │   ├── retry.py        Exponential backoff decorator (175 lines)
    │   │   ├── politeness.py   Rate limiting + robots.txt (215 lines)
    │   │   ├── context.py      Run lifecycle + failure evidence (225 lines)
    │   │   └── scheduler.py    APScheduler job wiring (179 lines)
    │   │
    │   ├── pages/         Page Objects — the ONLY place elements are found
    │   │   ├── base.py         BasePage: the interaction vocabulary (429 lines)
    │   │   ├── saucedemo.py    LoginPage, InventoryPage, CartPage, CheckoutPage
    │   │   ├── books.py        CatalogPage, ProductPage, PaginationPage
    │   │   └── demoqa.py       PracticeFormPage
    │   │
    │   ├── flows/         Business tasks composed from page objects
    │   │   ├── base.py         BaseFlow + FlowResult + the registry (298 lines)
    │   │   ├── login.py        (91 lines)
    │   │   ├── purchase.py     (136 lines)
    │   │   ├── scrape.py       (99 lines)
    │   │   ├── form.py         (146 lines)
    │   │   └── monitor.py      Diffing + alerting (332 lines)
    │   │
    │   ├── storage/       Persistence and export
    │   │   ├── models.py       SQLAlchemy tables: Run, Record (120 lines)
    │   │   ├── repository.py   All database reads/writes (246 lines)
    │   │   ├── normalise.py    dicts -> typed pandas DataFrame (167 lines)
    │   │   └── exporters.py    DataFrame -> CSV / formatted Excel (164 lines)
    │   │
    │   └── notify/        Pluggable alerting
    │       ├── base.py         Notifier ABC + Message + Attachment (137 lines)
    │       ├── console.py      Logs the alert (the default)
    │       └── email.py        Sends it over SMTP (158 lines)
    │
    └── tests/
        ├── audit.py           AST helpers the convention guards are built on
        ├── unit/              610 tests, WebDriver fully mocked, no network
        │   ├── conftest.py    Autouse fixture blocking real driver downloads
        │   ├── test_conventions.py  Turns CLAUDE.md rules into build failures
        │   ├── test_hardening.py    Guards the HARDENING.md findings
        │   └── ... (17 more test files)
        └── e2e/               13 tests, real headless browser, real sites
            ├── conftest.py    Skips itself if no browser is installed
            └── test_e2e_flows.py
```

### Folders you can safely ignore

These are generated caches, not source:

- `__pycache__/` — compiled Python bytecode
- `.mypy_cache/`, `.pytest_cache/` — tool caches
- `src/autopilot.egg-info/` — packaging metadata from `pip install -e .`
- `.coverage` — the coverage database

---

## 5. The architecture: five layers and one rule

The whole codebase is five layers stacked on top of each other.

```
  ┌───────────────────────────────────────────────────────────┐
  │  ENTRY POINTS                                             │
  │  cli.py (you typed a command)                             │
  │  core/scheduler.py (a timer fired)                        │
  │              both call the same function:                 │
  │                    runner.run_flow()                      │
  └────────────────────────┬──────────────────────────────────┘
                           │
  ┌────────────────────────▼──────────────────────────────────┐
  │  RUN LIFECYCLE — core/context.py                          │
  │  Stamps a run_id · configures JSON logging                │
  │  Creates the browser · guarantees it is closed            │
  │  Saves screenshot + page source if anything failed        │
  └────────────────────────┬──────────────────────────────────┘
                           │ hands down the driver
  ┌────────────────────────▼──────────────────────────────────┐
  │  FLOWS — the business task                                │
  │  "log in", "buy 3 things", "scrape 50 pages"              │
  │  Wrapped in retry. Never touches the driver directly.     │
  └────────────────────────┬──────────────────────────────────┘
                           │ calls page-object methods only
  ┌────────────────────────▼──────────────────────────────────┐
  │  PAGES — one class per web page                           │
  │  Holds every locator. The ONLY layer allowed to call      │
  │  find_element. Exposes verbs: login(), add_to_cart()      │
  └────────────────────────┬──────────────────────────────────┘
                           │ uses WaitHelper for every sync point
  ┌────────────────────────▼──────────────────────────────────┐
  │  CORE — infrastructure                                    │
  │  driver factory · explicit waits · retry · config         │
  │  JSON logging · politeness (rate limit + robots.txt)      │
  └────────────────────────┬──────────────────────────────────┘
                           │ produces records
  ┌────────────────────────▼──────────────────────────────────┐
  │  STORAGE  pandas normalise -> SQLite -> CSV / Excel       │
  │  NOTIFY   Notifier ABC -> console · email                 │
  └───────────────────────────────────────────────────────────┘
```

### The one rule

**Layers only ever call downwards.**

- A flow may call a page object. A page object may **not** call a flow.
- A page object may call `core`. `core` may **not** import `pages`.
- A flow that reached past a page object to grab the driver itself would **fail the
  build** — there is a test for it.
- A page object that built its own browser would **fail the build** — there is a test for
  that too.

### Why this matters (the payoff)

Look at what `PurchaseFlow.execute` reads like:

```
add_to_cart → open_cart → checkout → fill_information → finish → confirmation_text
```

There is **no CSS in it**. No `find_element`. No `By.ID`. It reads like a description of
what a shopper does.

Now suppose saucedemo redesigns its site tomorrow and renames every CSS class. What has to
change? **Only `pages/saucedemo.py`.** The flow, the runner, the storage, the CLI — all
untouched. That is the entire point of the Page Object Model, and it is why the rule about
`find_element` is enforced by a test rather than left as a suggestion.

---

## 6. Full execution trace: what happens when you press Enter

Let us trace this exact command all the way through:

```bash
autopilot run --flow scrape --max-pages 2 --export
```

### Step 1 — The shell finds the program

`pyproject.toml` declares:

```toml
[project.scripts]
autopilot = "autopilot.cli:main"
```

When you ran `pip install -e .`, this created an `autopilot` command that calls the `main`
function in `cli.py`. (`python -m autopilot` goes through `__main__.py`, which delegates to
exactly the same `main`.)

### Step 2 — `cli.py:main()` parses the arguments

`build_parser()` constructs an `argparse` parser with four subcommands (`run`,
`list-flows`, `schedule`, `report`). Parsing turns your command into an object:

```python
args.command   = "run"
args.flow      = "scrape"
args.max_pages = 2
args.export    = True
args.headless  = None        # you did not say either way
args.config    = "configs/default.yaml"
```

Then `configure_logging(level="INFO")` installs the JSON log formatter, and the handler
table dispatches to `_command_run(args)`.

### Step 3 — Configuration is loaded and validated

`_load_config("configs/default.yaml")` calls `Config.load(path)`, which:

1. reads and parses the YAML file,
2. loads `.env` into the environment (without overwriting anything already set),
3. overlays any `AUTOPILOT_SECTION__KEY` environment variables,
4. rejects unknown sections or keys — **a typo fails the run instead of being silently
   ignored**,
5. coerces every value to its declared type (`"1920x1080"` becomes `(1920, 1080)`,
   `"false"` becomes `False`, `"artifacts/downloads"` becomes a `Path`),
6. runs `validate()` for cross-field rules — browser must be supported, implicit wait must
   be exactly 0, timeouts must be positive.

The result is a **frozen** `Config` object that cannot be mutated afterwards.

### Step 4 — `runner.run_flow()` takes over

This is the single code path a flow is run through, used by both the CLI **and** the
scheduler. That is deliberate: it stops the scheduled path and the interactive path from
drifting apart (the classic version of that bug being a scheduled run that quietly stops
persisting its results because persistence lived in the CLI).

```python
flow_cls = get_flow("scrape")            # looks up ScrapeCatalogFlow in the FLOWS registry
store    = _default_repository(config)   # opens autopilot.db, creates tables if missing

with RunContext(config) as ctx:          # <-- the browser opens here
    flow = flow_cls(config, max_pages=2)
    result = flow.run(ctx)
                                         # <-- the browser closes here, guaranteed

store.save_run(result)                   # write the run + its records to SQLite
# ... then export to CSV + Excel because --export was passed
```

**How did `get_flow("scrape")` know about `ScrapeCatalogFlow`?** Importing
`autopilot.flows` runs `flows/__init__.py`, which imports every flow module. Each flow
class carries the `@register_flow` decorator, which adds it to the `FLOWS` dictionary keyed
by its `name` attribute. So merely importing the package populates the registry. Adding a
new flow means writing one file — no `if/elif` chain to edit anywhere.

### Step 5 — `RunContext.__enter__` starts the run

```python
run_id = "a3f9c21b04e7"           # 12 random hex characters
configure_logging(run_id=run_id)  # every log line from now on carries this id
bind_run_id(run_id)
started_at = now()
log "run.start"
driver = DriverFactory(config).create()   # <-- Chrome actually launches
```

Inside `DriverFactory.create()`:

1. `browser_spec("chrome")` returns the recipe (which Options class, which Service class).
2. `build_options()` assembles the Chrome flags: `--headless=new`, `--no-sandbox`,
   `--disable-dev-shm-usage`, window size, download directory preferences.
3. `_build_service()` asks `webdriver-manager` for the chromedriver path. **If that fails**
   (no network, a proxy, a locked cache) it logs the reason and falls back to Selenium
   Manager, which ships with Selenium 4 and can use a locally cached binary. A run on an
   air-gapped CI box still works.
4. `webdriver.Chrome(service=..., options=...)` — the browser process now exists.
5. `driver.implicitly_wait(0)` and `driver.set_page_load_timeout(30)`.

> **Subtle but important:** step 5 is wrapped in a `try/except` that quits the driver
> before re-raising. If configuring the driver failed, the browser process would already
> exist while no caller holds a reference to it — and `RunContext.__exit__` never runs,
> because `__enter__` never completed. That is the classic "why does this CI box have 200
> chromedriver processes" bug. It was found in the pre-merge audit and is documented as
> finding **H1** in `HARDENING.md`.

### Step 6 — `BaseFlow.run()` wraps the work

```python
started_at = now()
log "flow.start"

attempt = retry_from_config(config)(lambda: self.execute(ctx))

try:
    records, metrics = attempt()
except Exception as exc:
    ctx.capture_artifacts("failure")     # screenshot + full page HTML
    log "flow.failed"
    return FlowResult(status="failed", error=..., ...)   # <-- RETURNS, does not raise

return FlowResult(status="success", records=records, metrics=metrics, ...)
```

Two things to notice:

1. **`retry_from_config`** wraps `execute` so that a `TimeoutException`,
   `StaleElementReferenceException` or `WebDriverException` triggers up to 3 attempts with
   exponential backoff (0.5s, then 1.0s, plus jitter).

2. **A failed run is a result, not an exception.** `run()` catches everything and returns a
   `FlowResult` with `status="failed"`. That result gets saved to the database right next
   to the successful ones. This is what makes *"this scrape has failed every night for a
   week"* a database query rather than an archaeology exercise through old log files.

   A side effect worth understanding: because `BaseFlow.run` swallows the exception,
   `RunContext.__exit__` normally sees no exception at all. That is why `BaseFlow.run`
   itself calls `ctx.capture_artifacts("failure")` — the evidence is captured at the point
   the failure is known, not left to the context manager.

### Step 7 — `ScrapeCatalogFlow.execute()` does the real work

```python
catalog = CatalogPage(ctx.driver, config)      # both page objects share ONE browser
pager   = PaginationPage(ctx.driver, config)

catalog.open_page(1)                           # navigate to /catalogue/page-1.html

for page_number in pager.iter_pages(max_pages=2):
    page_records = catalog.records()           # read the 20 book cards on this page
    records.extend(page_records)
    ctx.step("scrape.page_done", page=page_number, books_total=len(records))
```

`iter_pages` is a **generator**. Each time round it yields the current page number, then
asks the site `has_next()`, and if so clicks the Next link — which navigates the shared
browser. So when `catalog.records()` runs on the next iteration, it reads whatever page the
browser is now on. Two page objects, one browser, no coordination code needed.

Crucially, the loop is driven by **the site**, not by a hard-coded `range(50)`. It stops
when the pager says there is no next page, so a catalogue that grows or shrinks is still
walked completely.

### Step 8 — Inside `catalog.records()`, every page load is polite

`CatalogPage.open()` (inherited from `BasePage`) does this before navigating:

```python
target = self.url_for(path)                     # build the absolute URL
self.politeness.before_navigation(target)       # 1. robots.txt check  2. rate limit
log "page.open"
self.driver.get(target)                         # only now do we actually navigate
```

`before_navigation` checks `robots.txt` **first** so a disallowed URL fails immediately
rather than after a pointless wait, then sleeps only the *remaining* time needed to honour
the 0.5s minimum interval between requests.

> This is one of only **two** places in the entire codebase allowed to call `time.sleep`,
> and it is not waiting for the page — it is waiting because we promised not to ask again
> this soon. The other is retry backoff. See [section 16](#16-the-rules-of-this-codebase-and-how-they-are-enforced).

### Step 9 — Reading a book off the page

```python
for card in self.book_cards():              # wait for article.product_pod elements
    title  = card.find_element(*self.CARD_TITLE).get_attribute("title")
    price  = parse_price(card.find_element(*self.CARD_PRICE).text)       # "£51.77" -> 51.77
    rating = parse_rating(card.find_element(*self.CARD_RATING)
                              .get_attribute("class"))                   # "star-rating Three" -> 3
```

Note the awkward details this site deliberately has, and how each is handled:

- The **title** is read from the link's `title` attribute, not its visible text, because
  the visible text is truncated with an ellipsis for long titles.
- The **rating** is encoded in a CSS class (`star-rating Three`), not the text, so it is
  read from the class attribute and mapped through a word-to-number table.
- The **availability** is free text (`"In stock (22 available)"`), so the number is pulled
  out with a regular expression.

Each of these has its own small parser function with its own tests, rather than being
inlined into the flow — because each is the kind of thing that silently produces zeros if
you get it wrong.

### Step 10 — The result comes back and is persisted

`execute` returns `(records, metrics)`:

```python
records = [ {"title": "A Light in the Attic", "price": 51.77, "rating": 3,
             "availability": 1, "in_stock": True, "url": "http://..."},
            ... 39 more ... ]

metrics = {"pages_visited": 2, "books": 40, "empty_pages": 0,
           "books_per_page": 20.0, "in_stock": 40, "max_pages": 2,
           "price_min": 13.99, "price_max": 57.25, "price_mean": 38.48}
```

`BaseFlow.run` wraps that in a `FlowResult`, `RunContext.__exit__` closes the browser, and
back in `runner.run_flow`:

```python
store.save_run(result)     # 1 row in `runs`, 40 rows in `records` (payload as JSON)

frame = to_dataframe(result.records)     # -> typed pandas DataFrame
export_all(frame, "reports", "scrape-a3f9c21b04e7")
# writes reports/scrape-a3f9c21b04e7.csv and reports/scrape-a3f9c21b04e7.xlsx
```

### Step 11 — The exit code

```python
return EXIT_OK if result.succeeded else EXIT_FLOW_FAILED
```

Exit codes are part of the contract, because a cron job reads them:

| Code | Meaning | What to do |
| ---- | ------- | ---------- |
| `0` | The command succeeded | Nothing |
| `1` | The flow ran but failed | Go look at the website |
| `2` | The command could not run at all | Go look at your configuration |

That distinction is the whole value. A `1` means the site changed or is down. A `2` means
you typed something wrong or your config file is broken. Two different people get paged.

---

## 7. Deep dive: the core layer

`core/` is pure infrastructure. It knows nothing about books, shops or forms.

### `core/exceptions.py` — the error family

Every error this project raises inherits from `AutoPilotError`:

```
AutoPilotError
├── ConfigError            configuration missing, malformed or inconsistent
├── ElementNotFoundError   an explicit wait expired
├── FlowError              a flow could not complete its task
├── StorageError           a database or export write failed
└── NotificationError      an alert could not be delivered
```

**Why one base class?** A caller can catch the whole family with a single `except
AutoPilotError` while still being able to discriminate on the specific type when it wants
to. `cli.py` uses exactly that: it catches `ConfigError` first (exit code 2, "check your
config"), then `AutoPilotError` as a fallback.

`ElementNotFoundError` deserves a note. It wraps Selenium's `TimeoutException` so the
message names *the locator and the condition*:

```
Timed out after 10s waiting for visibility of locator ('css selector', 'article.product_pod')
```

Selenium's own version is `TimeoutException: Message:` with an empty body — the least
useful failure a browser test can produce.

### `core/logging.py` — structured JSON logging

Every log line is one JSON object:

```json
{"timestamp":"2026-08-22T11:52:10.479Z","level":"INFO","logger":"autopilot.flows.scrape",
 "run_id":"a3f9c21b04e7","event":"scrape.page_done","page":3,"books_on_page":20,"books_total":60}
```

**Why JSON instead of readable text?** Because a run can be replayed, filtered, or shipped
to a log aggregator with no parsing heuristics. You can ask "show me every `scrape.page_done`
where `books_on_page` was less than 20" with a one-line query. With plain text you would be
writing regular expressions against your own log format.

Key pieces:

- **`JsonFormatter`** — turns a `LogRecord` into that JSON line. Anything passed via
  `extra=` that is not a standard logging attribute gets merged into the payload.
- **`_CURRENT_RUN_ID`** — a `ContextVar` holding the current run id. Because it is a
  context variable, call sites never have to thread a run id through their arguments; the
  logger picks it up automatically.
- **`log_step(logger, event, **fields)`** — the call every flow and page object uses. One
  consistent shape everywhere: an event name plus arbitrary structured fields.
- **`_CurrentStdout`** — a small write proxy. `logging.StreamHandler` binds its stream once
  at construction, which breaks when something legitimately swaps `sys.stdout` afterwards
  (a CLI redirect, a test harness capturing output). Forwarding on every write keeps the
  handler pointed at the real current stdout.

### `core/config.py` — layered configuration

The largest core module (545 lines), and worth understanding well. Covered in full in
[section 13](#13-the-configuration-system).

### `core/driver.py` — the browser factory

**This is the only module in the entire codebase permitted to instantiate a WebDriver.**
There is a test that fails the build if `webdriver.Chrome()` appears anywhere else.

Why so strict? Because driver lifetime is the one thing that leaks real operating-system
resources. If any file could create a browser, then any file could forget to close one, and
you would be hunting orphaned `chromedriver` processes across the whole codebase. Confining
creation to one file makes lifetime a single, auditable concern.

Two entry points:

- **`create()`** — builds a driver. The caller must quit it.
- **`session()`** — a context manager that yields a driver and quits it in a `finally`,
  guaranteed.

Plus `quit_driver(driver)`, a module-level function that swallows errors from an
already-dead session. **Teardown must never mask the exception that caused the teardown**,
so a failure to quit is logged and dropped rather than raised.

One design detail worth calling out: `browser_spec(name)` builds its recipe **inside the
function** rather than in a module-level table. A table built at import time would freeze
its references to `ChromeOptions`, `webdriver.Chrome` and friends, making the module
impossible to patch in a test — which is exactly how a unit test ends up quietly
downloading a real chromedriver.

### `core/waits.py` — explicit waits

**Every synchronisation point in AutoPilot goes through this module.** That is the whole
point: if no call site ever constructs a `WebDriverWait` itself, then no call site can
quietly reach for `time.sleep` when a wait is awkward to express.

`WaitHelper` wraps Selenium's `WebDriverWait` with a typed, well-named vocabulary:

| Method | Waits until… |
| ------ | ------------ |
| `present(locator)` | the element exists in the DOM (may be invisible) |
| `visible(locator)` | the element exists **and** is displayed |
| `clickable(locator)` | the element is visible **and** enabled |
| `all_present(locator)` | at least one match exists; returns all |
| `all_visible(locator)` | every match is displayed |
| `invisible(locator)` | the element is gone or hidden |
| `text_in(locator, text)` | the element's text contains `text` |
| `title_contains(fragment)` | the tab title contains `fragment` |
| `url_contains(fragment)` | the URL contains `fragment` |
| `stale(element)` | that element reference has gone stale |
| `frame_and_switch(locator)` | an iframe is available, and switches into it |
| `alert()` | a JavaScript alert appears |
| `custom(condition)` | any caller-supplied condition |

`stale()` is the elegant one. How do you wait out a page transition without guessing at a
sleep? Grab an element from the *old* page, trigger the navigation, then wait for that
reference to become stale. When it does, the old page is definitively gone.

Every method funnels through `until()`, the single place a `WebDriverWait` is constructed,
which converts a `TimeoutException` into an `ElementNotFoundError` naming the locator and
the condition.

### `core/retry.py` — exponential backoff

Browser automation fails transiently for reasons that have nothing to do with your code: a
slow render, a re-attached DOM node, a driver that briefly stops answering. Retrying those
is not papering over a bug — it is acknowledging that the browser is a concurrent system.

```python
@retry(attempts=3, base_delay=0.5, max_delay=8.0, jitter=0.1)
def do_something_flaky():
    ...
```

The delay is computed by `compute_delay`:

```
attempt 1 fails -> wait 0.5s  (+ up to 10% random jitter)
attempt 2 fails -> wait 1.0s  (+ jitter)
attempt 3 fails -> give up, re-raise the original exception
```

Doubling each time, capped at `max_delay`. **Jitter matters** when several jobs retry in
lockstep: without it they re-collide on exactly the same schedule forever.

Retryable exception types are `TimeoutException`, `StaleElementReferenceException`,
`ElementClickInterceptedException`, `WebDriverException` and `ElementNotFoundError`.
Anything else propagates immediately — there is no point retrying a `TypeError`.

**This module contains one of only two `time.sleep` calls in the codebase**, and it is
spacing out retries, never waiting for a page.

### `core/politeness.py` — being a well-behaved bot

Two obligations, both owed to the site rather than to our own code.

**`RateLimiter`** — enforces a minimum interval between requests. Only the *remaining* time
is slept, so a step that already took longer than the interval costs nothing extra:

```python
elapsed   = now - last_request
remaining = min_interval - elapsed
if remaining > 0:
    sleep(remaining)
```

**`RobotsPolicy`** — fetches and caches `robots.txt` per host, so a 50-page walk fetches it
exactly once. A host whose `robots.txt` cannot be fetched is treated as **permissive** —
that is the convention every mainstream crawler follows, and the alternative would make the
bot fail closed on any transient network blip.

**`Politeness`** bundles both for the page layer. `before_navigation(url)` checks robots
first (so a disallowed URL fails immediately rather than after a pointless wait), then
applies the rate limit.

This is the **second and last** module allowed to call `time.sleep`.

### `core/context.py` — the run lifecycle

`RunContext` is a context manager owning one run from end to end.

```python
with RunContext(config) as ctx:
    # ctx.driver     -> the live browser
    # ctx.run_id     -> "a3f9c21b04e7"
    # ctx.step(...)  -> log a structured step
    ...
# browser is closed here, guaranteed, by any exit route
```

`__enter__` configures logging, stamps the run id, records the start time, and creates the
driver.

`__exit__` does three things in a specific order:

1. Stamps the finish time.
2. If an exception is escaping: logs `run.failed` and calls `capture_artifacts("failure")`.
3. **In a `finally`**: quits the driver.

That `finally` is deliberate — an exception raised *while capturing artifacts* must not be
able to leak a browser process.

The return type is annotated `Literal[False]` rather than `bool`. That is not pedantry: a
context manager whose `__exit__` returns `True` **swallows** the exception. Typing it as
`Literal[False]` lets the type checker *prove* this context manager can never silently turn
a failed run into a successful one.

**`capture_artifacts`** writes two files into `artifacts/screenshots/<run-id>/failure/`:

- `screenshot.png` — what the browser was looking at
- `page_source.html` — the complete HTML at the moment of failure

Both capture attempts are individually wrapped in try/except and their failures are logged
and swallowed. Artifact capture is *diagnostic*; a broken screenshot must never replace the
real error with its own.

> **Why both a screenshot and the page source?** A screenshot shows you what a human would
> have seen. The page source lets you check whether the element you were waiting for was
> actually in the DOM under a different selector. A headless failure with neither is a
> failure you cannot diagnose without reproducing it — and the failures worth diagnosing
> are exactly the ones that do not reproduce.

### `core/scheduler.py` — timed runs

Turns the YAML `schedules:` block into APScheduler jobs.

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

`build_scheduler` walks that list, validates each entry (must have a `flow`, must name a
supported trigger), strips the keys AutoPilot consumes itself (`name`, `flow`, `trigger`,
`settings`) and passes everything else straight through to APScheduler. So anything
APScheduler accepts — `day_of_week`, `minutes`, `start_date` — works in the YAML without a
code change.

**The single most important property here:** `build_job` wraps every run so that a failing
job **cannot kill the scheduler**. APScheduler runs jobs on a worker thread; an exception
escaping a job takes down that execution. A scheduler that silently stops running its
nightly scrape is worse than one that never ran it, because nobody notices.

`run_once(config)` runs every configured job immediately. This is the smoke test for a
`schedules:` block — it proves the jobs are wired up correctly without waiting until 02:30
to find out they are not.

---

## 8. Deep dive: the pages layer

### The idea, stated plainly

**A selector is the least stable thing in a browser test.** Websites get redesigned. CSS
classes get renamed. When that happens, exactly one file should need editing.

So: one class per page. Every locator for that page is a class-level constant. Every action
on that page is a method. And `find_element` is **forbidden everywhere else**.

### `pages/base.py` — `BasePage`

The abstract base every page inherits. It owns the driver, the wait helper and the
politeness policy, and provides the interaction vocabulary.

```python
class LoginPage(BasePage):
    BASE_URL = "https://www.saucedemo.com"
    PATH = "/"
    USERNAME: Locator = (By.ID, "user-name")
    PASSWORD: Locator = (By.ID, "password")
    SUBMIT:   Locator = (By.ID, "login-button")
```

**Navigation**

| Method | What it does |
| ------ | ------------ |
| `url_for(path, **query)` | Builds an absolute URL from `BASE_URL` + `PATH` + query string |
| `open(path, **query)` | Checks robots.txt, applies the rate limit, then navigates |
| `current_url` | Where the browser is now |
| `page_title` | The browser tab title |
| `page_source` | The full HTML |

> Note `page_title`, not `title`. It is named that way so a page object is free to expose
> its own *content* title — a book's name, say — as `title()` without silently shadowing a
> property and returning a bound method to a surprised caller.

**Locating**

| Method | Behaviour |
| ------ | --------- |
| `wait_for(locator)` | Wait for presence, return the element |
| `find(locator)` | Wait for visibility, return the element |
| `find_all(locator)` | Return every match; **an empty list on timeout**, not an error |
| `is_visible(locator, timeout)` | Returns `True`/`False`. A **question**, not an assertion |

`is_visible` is worth pausing on. A timeout answers "no" rather than raising. The docstring
gives the practical advice: pass a **short** `timeout` when the expected answer is "no", or
the check costs the full default wait every time. That is why
`InventoryPage.cart_count()` uses `timeout=2` and `PaginationPage.has_next()` uses
`timeout=3` — on the last page the answer is "no", and paying 10 seconds for it fifty times
would dominate the run.

**Interactions**

| Method | Notes |
| ------ | ----- |
| `click(locator)` | Waits for clickable, clicks, **retries once on a stale reference** |
| `type_text(locator, text, clear=True)` | Clears then types; also retries once on stale |
| `text_of(locator)` | Visible text, stripped |
| `texts_of(locator)` | One string per matching element |
| `attribute_of(locator, name)` | One HTML attribute |
| `select_dropdown(locator, value=/text=/index=)` | Native `<select>` only; exactly one criterion required |
| `check(locator, checked=True)` | Sets a checkbox/radio to a state |
| `click_element(element, locator)` | Clicks an already-located element, with a JS fallback |
| `upload_file(locator, path)` | Attaches a file to `<input type="file">` |
| `scroll_into_view(locator)` | Scrolls the element to the middle of the viewport |
| `screenshot(path)` | Saves a PNG |

Three of these encode hard-won lessons:

1. **`click` retries once on stale.** Between the wait resolving and the click landing, a
   framework re-render can swap the node out. That single retry removes the most common
   source of flake in this codebase.

2. **`check` skips the click when the control is already in the requested state.** Clicking
   a checked box *unchecks* it — the most common way a "fill the form" helper silently does
   the opposite of what it says.

3. **`click_element` falls back to a scripted click.** Some controls are covered by a
   sticky header or an advertisement overlay that a plain click cannot reach. Selenium
   raises `ElementClickInterceptedException`. A JavaScript click
   (`arguments[0].click()`) is the documented workaround — and it is far preferable to
   sleeping and hoping the overlay goes away.

And one that improves error messages: `upload_file` checks the file exists first, because
Selenium would otherwise report a confusing "invalid argument" from the driver.

### `pages/saucedemo.py` — the shop

Contains two **shared components** and four page classes.

**Shared components** exist because saucedemo renders the product card identically in two
places — the inventory listing and the cart:

```python
class ProductComponent:
    ITEM_NAME:  Locator = (By.CLASS_NAME, "inventory_item_name")
    ITEM_PRICE: Locator = (By.CLASS_NAME, "inventory_item_price")

class ErrorBannerComponent:
    ERROR: Locator = (By.CSS_SELECTOR, '[data-test="error"]')
```

Declaring them once rather than twice is what "extract a shared component" means. When
saucedemo renames that class, exactly one line changes. There is a **test that fails the
build if two page classes declare the same selector**.

| Class | Represents | Key methods |
| ----- | ---------- | ----------- |
| `LoginPage` | The login form | `login(user, pass)`, `is_error_visible()`, `error_message()` |
| `InventoryPage` | The product listing | `products()`, `add_to_cart(name)`, `cart_count()`, `open_cart()`, `sort_by(text)` |
| `CartPage` | The shopping cart | `items()`, `item_names()`, `is_empty()`, `remove(name)`, `checkout()` |
| `CheckoutPage` | All three checkout steps | `fill_information(...)`, `continue_to_overview()`, `finish()`, `summary_subtotal()`, `summary_total()`, `confirmation_text()` |

Two decisions worth understanding:

**`LoginPage.login()` does not assert success.** Whether the credentials were good is the
*caller's* question, and both outcomes are legitimate results. A `login` method that
crashed on a wrong password could never be used to test that wrong passwords are rejected.

**`CheckoutPage` covers three URLs in one class.** saucedemo splits checkout across
`/checkout-step-one.html`, `/checkout-step-two.html` and `/checkout-complete.html`. They
share one page object because they are one user-visible task; a flow juggling three objects
for a single checkout would read worse for no benefit. This is a judgement call, and the
docstring says so explicitly.

**`add_to_cart` locates the button *within* the matching card**, rather than by deriving an
id from the product name. That way a change to the site's id scheme cannot silently add the
wrong product.

**`parse_price`** handles `"$29.99"`, `"Total: $58.29"` and `"-$3.00"`. The minus sign is
captured separately because it sits *before* the currency symbol, so a single run of
characters is not a valid float. If nothing parses, it raises rather than returning `0.0` —
silently returning zero would corrupt every downstream total.

### `pages/books.py` — the bookshop

| Class | Represents |
| ----- | ---------- |
| `CatalogPage` | One page of 20 book cards |
| `ProductPage` | A single book's detail page |
| `PaginationPage` | The pager (Next / Previous / "Page 3 of 50") |

Three parsers, each with its own tests:

```python
parse_price("£51.77")                  ->  51.77
parse_rating("star-rating Three")      ->  3
parse_availability("In stock (22 available)")  ->  22
```

Note the different failure policies, and why they differ:

- `parse_price` **raises** on failure. An unparseable price returning `0.0` would quietly
  poison every average and total computed downstream.
- `parse_rating` returns `0`. A missing rating is a legitimate state on this site, not a
  parse failure.
- `parse_availability` returns `0`. That is exactly what the site shows for an
  out-of-stock title.

**`PaginationPage.iter_pages(max_pages)`** is the generator that drives the whole walk:

```python
visited = 0
while True:
    visited += 1
    yield visited                      # caller reads the current page here
    if max_pages and visited >= max_pages:
        return                         # capped
    if not self.has_next():
        return                         # the site says we are done
    self.click(self.NEXT)              # navigate
```

It clicks `NEXT` directly rather than calling `next_page()`, because `has_next()` was just
answered and `next_page()` would ask the browser the same question again. Over a 50-page
walk that is 50 redundant explicit waits.

### `pages/demoqa.py` — the awkward form

This is the most realistic page in the project: a React app with custom widgets that are
**not** native HTML controls. Every method here exists because something normal does not
work.

| Problem | Solution in this file |
| ------- | --------------------- |
| The gender radio's real `<input>` is covered by a styled `<label>` — clicking the input raises "element click intercepted" | `_click_label` finds the label whose text matches and clicks *that* |
| Subjects is an autocomplete, not a dropdown | Type the text, **wait for the option to actually render**, then press Enter |
| The React date picker ignores `send_keys` because it keeps its own state | `Ctrl+A` to select-all first, then type, then Enter, then **wait for the picker to disappear** |
| State/City are `react-select` widgets, not `<select>` elements | Click the container to mount the menu, type into the hidden input, press Enter |
| City only populates after State is chosen | Do them in order, each waiting for its own menu |
| An advertisement iframe overlays the Submit button at some viewport sizes | `scroll_into_view` then `click_element`, whose scripted fallback gets through |

> **None of these are solved by sleeping.** Each is a wait for a specific condition. That is
> the difference between automation that works and automation that works on your machine.

The `fill(values)` convenience method fills the whole form from one dictionary, skipping
absent keys — so a caller can fill only the required fields.

---

## 9. Deep dive: the flows layer

### `flows/base.py` — the scaffolding

**`FlowResult`** — the outcome of one run:

| Field | Meaning |
| ----- | ------- |
| `flow` | `"scrape"` |
| `run_id` | `"a3f9c21b04e7"` |
| `status` | `"success"` or `"failed"` |
| `records` | The rows produced, as plain dicts |
| `metrics` | Scalar measurements worth keeping |
| `started_at` / `finished_at` | Timestamps |
| `error` | The failure message, if any |

Plus derived properties: `succeeded`, `record_count`, `duration_seconds`; and three output
methods: `raise_for_status()` (for callers that *do* want an exception), `as_dict()` (for
`--json`), `summary()` (the one-line human version — `"scrape success 1000 records in
42.10s"`).

**`BaseFlow`** — the abstract base. Subclasses implement exactly one method, `execute`, and
declare two class attributes:

```python
@register_flow
class ScrapeCatalogFlow(BaseFlow):
    name = "scrape"
    description = "Walk the books.toscrape catalogue and extract every title, price and rating"

    def execute(self, ctx: RunContext) -> tuple[list[dict], dict]:
        ...
        return records, metrics
```

Timing, retrying, logging, artifact capture and error wrapping all happen in `run()`,
**once**, for every flow. A flow author writes only the business steps.

**Settings resolution.** `BaseFlow.__init__` merges two sources:

```python
self.settings = {
    **config.flow_settings(self.name),                              # from configs/default.yaml
    **{k: v for k, v in settings.items() if v is not None},         # per-run overrides (CLI)
}
```

The `if v is not None` filter is what makes `--max-pages` optional: when you do not pass
it, `argparse` supplies `None`, which is filtered out, so the YAML value survives.

**The registry.**

```python
FLOWS: dict[str, type[BaseFlow]] = {}

@register_flow           # adds the class to FLOWS keyed by its `name`
class MyFlow(BaseFlow): ...
```

Using a registry rather than an `if/elif` chain means adding a flow touches exactly one
file — the new flow's own. `get_flow(name)` looks one up (raising a helpful `FlowError`
listing the available names if it misses), and `available_flows()` returns the
name→description mapping that `autopilot list-flows` prints.

### The flows themselves

Covered individually in [section 15](#15-the-five-flows-step-by-step).

---

## 10. Deep dive: the storage layer

### `storage/models.py` — the database schema

Two tables.

**`runs`** — one row per flow execution, successful **or not**:

| Column | Type | Notes |
| ------ | ---- | ----- |
| `id` | int | Surrogate primary key |
| `run_id` | str(64) | The 12-char id, unique + indexed |
| `flow` | str(64) | Indexed |
| `status` | str(16) | `success` / `failed`, indexed |
| `started_at`, `finished_at` | datetime | Timezone-aware |
| `duration_seconds` | float | |
| `record_count` | int | |
| `error` | text | Null on success |
| `metrics` | JSON | Flow-specific scalars |

**`records`** — the rows a run produced:

| Column | Type | Notes |
| ------ | ---- | ----- |
| `id` | int | Surrogate primary key |
| `run_id` | str(64) | Foreign key to `runs.run_id`, `ON DELETE CASCADE` |
| `key` | str(512) | **Indexed.** Stable identity for diffing across runs |
| `payload` | JSON | The record itself |
| `created_at` | datetime | |

Three design decisions worth understanding:

1. **Failed runs are stored.** "This flow has failed every night for a week" is only
   visible if the failures are in the table.

2. **The payload is JSON, not a wide table.** Different flows produce genuinely different
   shapes — a book has a `rating`, a purchased product has a `quantity`. A schema migration
   per flow would be a tax on adding flows.

3. **The `key` column is indexed.** It holds whatever identifies a record across runs (a
   book title, a product name). This is what makes snapshot diffing cheap.

### `storage/repository.py` — all database access

**The repository is the only place that opens a session.** Everything above it works in
plain dicts and `FlowResult` objects, so a flow never has to know SQLAlchemy exists and a
test never has to stand up a database to exercise a flow.

| Method | Purpose |
| ------ | ------- |
| `init_db()` | Create tables if missing |
| `save_run(result)` | Persist a `FlowResult` and all its records |
| `get_run(run_id)` | Fetch one run |
| `runs_for(flow, limit)` | List recent runs, newest first |
| `records_for(run_id)` | Return that run's payloads |
| `latest_run(flow, status)` | The most recent run of a flow |
| `latest_snapshot(flow)` | The records from the last **successful** run — what monitor diffs against |
| `delete_run(run_id)` | Delete a run and its records |
| `run_count(flow)` | Count stored runs |
| `dispose()` | Release the connection pool |

**`derive_key(payload)`** picks the field that identifies a record, trying in order:
`key`, `title`, `name`, `id`, `url`. For a book that lands on the title; for a saucedemo
product, on the name.

**Note on `delete_run`:** it deletes through the ORM rather than with a bulk `DELETE`, so
the `cascade="all, delete-orphan"` on the relationship removes the child records. A bulk
statement bypasses the cascade and would leave orphaned rows behind. That is a real
SQLAlchemy trap, and the docstring says so.

### `storage/normalise.py` — dicts to a typed DataFrame

Every flow produces a list of plain dicts. This module is the **single point** where those
become a DataFrame with known columns and known dtypes, so everything downstream — SQLite,
CSV, Excel, the diff — agrees on what a record looks like.

`to_dataframe(records)`:

1. Determines the column order (the union of keys, ordered by first appearance, unless you
   pass an explicit order).
2. Fills missing columns with `pd.NA`.
3. Coerces dtypes:
   - `price`, `total`, `subtotal` → float
   - `rating`, `availability`, `quantity` → int
   - `in_stock` → bool

Coercion is **forgiving**: a value that cannot be converted becomes `NaN`/`0` rather than
raising, because one malformed row should not discard the other 999.

An empty input still yields an empty DataFrame **with the right columns**, so a caller can
export or concatenate it without a special case.

Two rules apply here, and both are enforced by tests:

- **Vectorised only.** No `iterrows`, no `.apply(axis=1)`. On a 1000-row catalogue the
  difference is invisible; the habit is what matters.
- **A stable column order.** A CSV whose columns move between runs is a CSV nothing can
  diff.

`summarise(frame)` computes headline statistics — price min/max/mean/total, mean rating,
rating distribution, in-stock counts — using only vectorised aggregations.

### `storage/exporters.py` — CSV and Excel

**The CSV is for machines; the Excel workbook is for people.**

`to_csv(frame, path)` — straightforward, UTF-8, no index column.

`to_excel(frame, path)` — writes the sheet, then applies house formatting via
`_format_sheet`:

- Bold white headers on a dark navy fill
- Column widths auto-sized to the content, **capped at 60 characters** so one long URL
  cannot make a column unusable
- Currency number format (`#,##0.00`) on `price` / `total` / `subtotal`
- **Frozen header row** (`freeze_panes = "A2"`) so headers stay visible when scrolling
- **Autofilter** across the used range

That formatting is not decoration. It is the difference between a file someone can read at
a glance and one they have to reformat before they can use it.

`export_all(frame, directory, stem, formats)` writes several formats at once and returns a
`{format: path}` mapping. Filenames are `<flow>-<run_id>.csv` / `.xlsx`, so an export is
always traceable back to the run and the log lines that produced it.

---

## 11. Deep dive: the notify layer

A flow that finds something worth reporting should not know *how* it gets reported.

### `notify/base.py`

**`Attachment`** — a file to send alongside a notification. Held as **bytes, not a path**,
so a notifier can send something that was never written to disk (a diff table rendered in
memory). Two constructors: `from_text(filename, text)` and `from_path(path)`.

**`Message`** — subject, HTML body, attachments, metadata.

**`Notifier`** (ABC) — subclasses implement `send(message) -> bool`. The base class
provides `notify(subject, body, attachments, **metadata)`, which applies the configured
subject prefix (`[AutoPilot]`) and builds the `Message`. Flows call `notify`, never `send`.

### `notify/console.py`

The default backend, used in tests and dry runs. It writes a **structured log line** rather
than printing — so an alert raised during a scheduled run lands in the same JSON stream as
everything else that run did.

### `notify/email.py`

Sends an HTML email over SMTP with the diff attached as CSV.

**Every credential is read at *send* time, not at construction.** That ordering matters:
someone running the scraper with no SMTP configured never sees an error about email, while
someone who configured email badly finds out the moment they try to send.

The SMTP client is injected via `smtp_factory`, which is how the tests exercise the whole
send path without a mail server.

### The registry

```python
NOTIFIERS = {
    "console": ConsoleNotifier,
    "email":   EmailNotifier,
}
```

`notify.backend: email` in the YAML is all it takes to change delivery. Adding Slack or
Telegram means writing one class and adding one line here — **no flow changes**.

---

## 12. The entry points: cli.py and runner.py

### `cli.py`

Four subcommands, built with `argparse`:

```
autopilot run --flow {login,purchase,scrape,form,monitor}
              [--config FILE] [--headless | --no-headless]
              [--max-pages N] [--item-count N]
              [--export] [--output DIR] [--json]

autopilot list-flows
autopilot schedule [--config FILE] [--once]
autopilot report   [--list] [--flow F] [--run-id ID] [--format {csv,xlsx,both}]
```

`main()` parses, configures logging, then dispatches through a handler dictionary. It wraps
everything in the exception handling that produces the exit-code contract:

```python
try:
    return handlers[args.command](args)
except ConfigError as exc:      # bad config -> "go look at your configuration"
    return EXIT_USAGE           # 2
except AutoPilotError as exc:
    return EXIT_USAGE           # 2
except KeyboardInterrupt:
    return EXIT_USAGE           # 2
```

A flow that ran but failed returns `1` from `_command_run` instead.

Two small details worth noticing:

- **`--headless` / `--no-headless` are a mutually exclusive group with `default=None`.**
  `None` means "you did not say", so the YAML value wins. Only an explicit flag overrides
  it, via `_with_headless`, which uses `dataclasses.replace` to build a **new** config —
  the originals are frozen.

- **`_load_config` treats a missing default config as fine, but a missing named config as
  an error.** The built-in defaults are usable; a file you explicitly asked for and that
  does not exist is a mistake you want to hear about.

`_command_report` is the read-only path: with `--list` (or no arguments) it prints a table
of recent runs; with `--flow` or `--run-id` it re-exports a stored run's records without
touching a browser at all.

### `runner.py`

102 lines, one public function, and it is the architectural keystone:

```python
def run_flow(flow_name, config, repository=None, export=False, output=None, **settings):
    flow_cls = get_flow(flow_name)
    store = repository if repository is not None else _default_repository(config)

    with RunContext(config) as ctx:
        flow = flow_cls(config, **settings)
        result = flow.run(ctx)

    if store is not None:
        store.save_run(result)

    if export and result.records:
        frame = to_dataframe(result.records)
        export_all(frame, output or config.paths.reports, f"{result.flow}-{result.run_id}")

    return result
```

Both the CLI and the scheduler call this. "Run a flow" therefore means **exactly the same
thing** however it was triggered. Keeping it in one place is what stops the scheduled path
and the interactive path from drifting.

---

## 13. The configuration system

### The four layers

Lowest precedence first:

```
1. Built-in defaults        the dataclass field defaults in core/config.py
2. YAML file                configs/default.yaml
3. .env file                loaded by python-dotenv
4. Real environment         actual environment variables
```

Layers 3 and 4 use `AUTOPILOT_<SECTION>__<KEY>` names (note the **double** underscore
separating section from key):

```bash
AUTOPILOT_BROWSER__HEADLESS=false autopilot run --flow login
AUTOPILOT_WAITS__DEFAULT_TIMEOUT=30 autopilot run --flow scrape
```

Because `load_dotenv` is called with `override=False`, it does not clobber variables that
are already set — so the real environment naturally wins over `.env` with no extra logic.

### The sections

| Section | Dataclass | Controls |
| ------- | --------- | -------- |
| `browser` | `BrowserConfig` | name, headless, window size, user agent, download dir, page load timeout, implicit wait |
| `waits` | `WaitsConfig` | default timeout, poll frequency |
| `retry` | `RetryConfig` | attempts, base delay, max delay, jitter |
| `paths` | `PathsConfig` | artifacts dir, reports dir, database URL |
| `politeness` | `PolitenessConfig` | request delay, respect robots, contact string |
| `notify` | `NotifyConfig` | backend, subject prefix |
| `flows` | free-form dict | per-flow settings, owned by the flows |
| `schedules` | free-form list | APScheduler jobs |

The first six are **strictly validated**. The last two are deliberately free-form, because
their shape is owned by the flows and by APScheduler.

### Validation — the part that saves you

**Unknown sections and unknown keys are errors:**

```
ConfigError: Unknown key(s) in section 'browser': ['headles'].
Known keys: ['download_dir', 'headless', 'implicit_wait', 'name', ...]
```

A typo fails the run immediately, instead of being silently ignored while you wonder why
your setting had no effect. That single behaviour eliminates an entire genre of wasted
afternoon.

**Type coercion** turns raw YAML/env strings into real types: `"1920x1080"` → `(1920, 1080)`,
`"false"`/`"no"`/`"0"`/`""` → `False`, `"artifacts/downloads"` → `Path`.

**Cross-field validation** in `validate()`:

- browser must be `chrome` or `edge`
- **`implicit_wait` must be exactly 0** — with an error message explaining why and pointing
  at `CLAUDE.md` section 4
- window size must be positive
- timeouts and poll frequency must be > 0
- retry attempts >= 1
- request delay must not be negative

### Secrets — deliberately not in the YAML

```python
username = config.credential("SAUCEDEMO_USERNAME")
```

`credential(key, default=None, required=True)` reads from the environment **at the point of
use**, and raises a helpful `ConfigError` if it is missing:

```
Missing credential 'SAUCEDEMO_USERNAME'. Copy .env.example to .env and set it —
credentials are never stored in the repository.
```

**Why at use time rather than at load time?** Because someone who only wants to run the
scraper should never be blocked by unconfigured SMTP settings. Errors arrive when they are
relevant.

There is also a **test that fails the build** if a string literal is ever assigned to a
credential-shaped variable name. Even saucedemo's public demo credentials load through the
config layer — hard-coding even a public credential teaches the next person the wrong
habit.

---

## 14. The data lifecycle: from a web page to an Excel file

```
  [1] HTML in the browser
       <article class="product_pod">
         <h3><a title="A Light in the Attic">A Light in the ...</a></h3>
         <p class="price_color">£51.77</p>
         <p class="star-rating Three"></p>
       </article>
              │
              │  CatalogPage.books() — locators + parsers
              ▼
  [2] A Book dataclass
       Book(title="A Light in the Attic", price=51.77, rating=3,
            availability=1, in_stock=True, url="http://...")
              │
              │  Book.as_record()
              ▼
  [3] A plain dict
       {"title": "...", "price": 51.77, "rating": 3, ...}
              │
              ├──────────────────────────────┐
              │                              │
              │ FlowResult.records           │ to_dataframe()
              ▼                              ▼
  [4a] SQLite                        [4b] pandas DataFrame
       runs:    1 row                     typed columns:
       records: 1000 rows                 price=float64, rating=int64,
       (payload as JSON,                  in_stock=bool
        key = the title)                       │
              │                                │ export_all()
              │                                ▼
              │                      [5] reports/scrape-<run_id>.csv
              │                          reports/scrape-<run_id>.xlsx
              │                              (bold frozen header, autofilter,
              │                               currency format)
              │
              │ Repository.latest_snapshot("monitor")
              ▼
  [6] Next run's monitor flow diffs new vs. old
       -> added / removed / price-changed
       -> Notifier.notify(subject, html_table, csv_attachment)
```

The `key` column is what makes step [6] work. Because `derive_key` stored the book title as
the record's key, and the key column is indexed, comparing two 1000-record snapshots is a
cheap dictionary operation rather than a nested scan.

---

## 15. The five flows, step by step

### `login` — classify the outcome

```
1. Read SAUCEDEMO_USERNAME / SAUCEDEMO_PASSWORD via config.credential()
2. LoginPage.open()                 -> robots check, rate limit, navigate
3. LoginPage.login(user, password)  -> type, type, click
4. Was there an error banner?
   ├── YES, containing "locked out"  -> outcome = "locked_out"
   ├── YES, anything else            -> outcome = "invalid_credentials"
   └── NO
        └── Is the inventory page loaded?
             ├── YES -> outcome = "success"
             └── NO  -> raise FlowError (the page changed shape; the
                        classification above can no longer be trusted)
```

**The lesson here:** three of these are *results*, not crashes. Only the fourth branch is a
genuine failure — the site did something the flow does not understand, so it refuses to
guess. A flow that crashed on "wrong password" could never be used to test that wrong
passwords are rejected.

Returns one record (`username`, `outcome`, `error`) plus metrics naming the outcome.

### `purchase` — buy things and verify

```
1. Log in; a rejected login is a hard FlowError here (unlike the login flow)
2. InventoryPage.product_names()
     -> fewer than item_count available? FlowError
3. add_to_cart() for the first N products
4. Check the cart badge shows exactly N        <- verification #1
5. open_cart()
6. Check the cart contents match what was added <- verification #2
7. checkout() -> fill_information() -> continue_to_overview()
8. Read summary_subtotal() and summary_total()
9. finish()
10. Check the confirmation heading contains "thank you for your order"  <- verification #3
      -> missing? FlowError
11. Cross-check: does the site's subtotal equal the sum of the item prices?  <- verification #4
```

**The lesson:** step 10 is the point of the whole flow. Every step before it can succeed
while the order silently fails to be placed. A purchase flow that does not verify the
confirmation is a purchase flow that always passes.

Verification #4 is the subtle one. It does not fail the run — it records
`subtotal_matches: true/false` in the metrics. That is a deliberate distinction: a
confirmation that never appeared means the *flow* broke; a subtotal that does not add up
means the *site* has a bug, which is data worth keeping rather than a reason to crash.

### `scrape` — walk the catalogue

```
1. CatalogPage + PaginationPage, both sharing one driver
2. catalog.open_page(1)
3. for page_number in pager.iter_pages(max_pages):
       records = catalog.records()        # ~20 books
       if empty and page_number == 1: FlowError  (selectors no longer match)
       if empty otherwise: count it, keep going
       accumulate + log "scrape.page_done"
4. Compute metrics: pages, books, in_stock, price min/max/mean
```

**The lessons:**

- **Zero hard-coded sleeps.** Every page transition is an explicit wait for the next page's
  cards. The only delay in the whole walk is the configured politeness interval.
- **The walk is driven by the site.** It stops when the pager says there is no next page,
  not after a hard-coded 50 iterations.
- **An empty first page is an error, not a success.** If the selectors stopped matching,
  returning zero books would look exactly like a successful run of an empty catalogue.
  That check is the difference between a monitoring system that works and one that quietly
  reports "no changes" forever.

### `form` — fill and verify

```
1. Assemble the values (settings, with defaults for anything absent)
2. If a picture was configured but the file is missing -> FlowError before opening a browser tab
3. PracticeFormPage.open() -> fill(values)  -> handles all the React awkwardness
4. submit()
5. No confirmation modal? -> FlowError ("a validation error most likely blocked it")
6. Read the modal's rows into {label: value}
7. Compare field by field; collect a human-readable string per mismatch
8. Return record + metrics including verified: bool and mismatch_count
```

**The lesson:** step 7 is the point. A form flow that only checks "a modal appeared" passes
happily when the state dropdown silently selected nothing. Comparing the echoed values
field by field is what makes the check real.

Note the tolerance built into `_mismatches`: a field the caller left blank is **skipped**
rather than reported, so filling only the required fields does not produce spurious
mismatches.

### `monitor` — diff and alert

```
1. previous = repository.latest_snapshot("monitor")     # last SUCCESSFUL monitor run
2. first_run = not previous
3. Run ScrapeCatalogFlow.execute() directly to get the current snapshot
4. diff = diff_snapshots(previous, current)
       added   = keys in new but not old
       removed = keys in old but not new
       changed = keys in both where any of price/rating/availability/in_stock moved
5. Alert?
   ├── first run                          -> NO (see below)
   ├── diff empty and not alert_on_no_change -> NO
   └── otherwise                          -> YES
6. Build subject + HTML table + CSV attachment, hand to the notifier
```

**Three lessons:**

1. **The first run is never alerted on.** With no previous snapshot every record is
   "added", and a 1000-line alert on day one is how people learn to ignore alerts.

2. **`WATCHED_FIELDS` deliberately excludes `url`.** A URL can change without the book
   itself changing. Diffing it would generate false alarms.

3. **The diff is precise, not binary.** It reports per-field movements with old and new
   values (`price: {"from": 51.77, "to": 49.99}`), not a bare "something is different".
   Scraping the same 1000 books every six hours is worth nothing on its own; knowing that
   three of them changed price since this morning is the whole product.

The `Diff` class renders itself two ways: `to_html()` for the email body (a real table) and
`to_csv()` for the attachment (one row per change, columns `change, key, field, from, to`).

---

## 16. The rules of this codebase, and how they are enforced

`CLAUDE.md` states nine binding rules. What makes them real is that
`tests/unit/test_conventions.py` and `tests/unit/test_hardening.py` turn them into **build
failures**. A rule that is only written down is a suggestion; a rule with a test is a
constraint.

Both files **parse the AST** rather than searching the text, using helpers in
`tests/audit.py`. That matters: a docstring that *mentions* `time.sleep` — like several in
this codebase — is not mistaken for a call to it.

### Rule 1 — No `time.sleep` for synchronisation

Allowed in exactly two modules, and neither is waiting for a page:

| Module | Why it may sleep |
| ------ | ---------------- |
| `core/retry.py` | Spacing out retry attempts (exponential backoff + jitter) |
| `core/politeness.py` | Rate limiting *our own* requests against a target site |

**Why this rule exists.** A sleep encodes a *guess* about how long a page takes. It is
simultaneously **too slow** (you padded it) and **too flaky** (one day the page is slower).
An explicit wait encodes the *condition you are actually waiting for* and returns the moment
it becomes true.

The audit holds the allowlist to exactly those two modules, so adding a third requires
editing `CLAUDE.md` first — a deliberate speed bump.

**The related rule:** the implicit wait is pinned to `0` in the driver factory *and*
validated at config load. Mixing implicit and explicit waits makes timeouts compound
unpredictably — a 10-second explicit wait behind a 10-second implicit wait does not take 10
seconds.

### Rule 2 — No `find_element` outside `pages/`

Flows talk to page objects; page objects talk to the driver. Enforced by AST scan.

### Rule 3 — No `webdriver.Chrome()` outside `core/driver.py`

Driver creation is one auditable concern. Enforced by AST scan.

### Rule 4 — No credential-shaped string literals

No string may be assigned to a variable named like a password or token. Secrets come from
the environment via `Config.credential()`.

### Rule 5 — Only approved automation targets

A URL outside the approved list fails a test.

### Rule 6 — A docstring on every module

Enforced by AST scan.

### The hardening layer

`tests/unit/test_hardening.py` guards the findings from the pre-merge audit in
`HARDENING.md`:

- **The driver cannot be created outside a guaranteed-teardown path.** (Finding H1: a
  driver that failed to configure would leave an orphaned browser process, because
  `RunContext.__exit__` never runs when `__enter__` never completed.)
- **`driver.get()` cannot be called outside `BasePage.open()`** — which is what applies
  robots.txt and rate limiting. A direct `driver.get()` elsewhere would silently bypass
  both.
- **No selector may be declared by two page classes.** Duplication means a shared component
  is missing. There are 68 locators in this codebase, each declared exactly once.

---

## 17. Testing, explained

### The two suites

| Suite | Count | What it does |
| ----- | ----- | ------------ |
| `tests/unit/` | 610 | WebDriver fully mocked. **No browser, no network.** |
| `tests/e2e/` | 13 | A real headless browser against the real sites |

```bash
pytest -m "not e2e"     # unit only — fast, always runnable
pytest -m e2e           # end-to-end — needs Chrome installed
python scripts/check.py # the full gate: black + flake8 + mypy + pytest + coverage
```

The `e2e` marker is declared in `pytest.ini`, and `--strict-markers` means a typo in a
marker name is an error rather than a silently ignored test.

### How 610 tests run without a browser

`tests/unit/conftest.py` has an **autouse fixture** — one that applies to every test in the
directory without being asked for:

```python
@pytest.fixture(autouse=True)
def no_real_driver_downloads(mocker):
    for factory in ("_chrome_manager", "_edge_manager"):
        mocker.patch(f"autopilot.core.driver.{factory}",
                     return_value=MagicMock(install=MagicMock(return_value=FAKE_DRIVER_PATH)))
```

This stubs out `webdriver-manager` for every unit test, so an accidental real driver
download **fails fast instead of hanging on a socket**. Tests that specifically want to
exercise the fallback path simply patch over the stub.

Everywhere else, the WebDriver itself is a `MagicMock` — a fake object that accepts any
method call and records it. A test can then assert "the flow called `add_to_cart` with
these three names" without a browser existing.

### Why the e2e suite skips rather than fails

`tests/e2e/conftest.py` looks for a Chrome or Edge binary in the usual places (including
Windows-specific install paths that `shutil.which` will not find). If it finds none, the
whole suite **skips**.

> Telling a developer that 13 tests "failed" for want of Chrome teaches them to ignore red
> builds. That is a real cost, and skipping is the correct trade.

The e2e suite is also more conservative about rate limiting than the defaults. These are
free demo sites run by people who did not have to publish them.

### The quality gate

`python scripts/check.py` runs four stages in order:

1. `black --check --diff .` — is the formatting canonical?
2. `flake8` — any lint errors?
3. `mypy src` — do the types hold?
4. `pytest -m "not e2e" --cov --cov-fail-under=85` — do the tests pass with enough coverage?

**Every stage runs even when an earlier one fails**, so a single invocation reports every
problem instead of only the first. `--fix` reformats in place; `--no-cov` skips the
coverage gate for a faster inner loop.

---

## 18. Running it yourself

### First-time setup

```bash
cd autopilot

# Install the package plus dev tools, in editable mode
python -m pip install -e ".[dev]"

# Create your .env from the template
cp .env.example .env            # PowerShell: Copy-Item .env.example .env
```

`.env` already contains saucedemo's public demo credentials. SMTP settings are only needed
if you switch `notify.backend` to `email`.

### Try it

```bash
# What can it do?
autopilot list-flows

# Scrape just 2 pages (40 books) and export to CSV + Excel
autopilot run --flow scrape --max-pages 2 --export

# Watch it happen in a visible browser
autopilot run --flow login --no-headless

# See the JSON result instead of the one-line summary
autopilot run --flow login --json

# What has been run before?
autopilot report --list

# Re-export a stored run without touching a browser
autopilot report --run-id a3f9c21b04e7 --format both

# Prove the scheduled jobs are wired up, without waiting until 02:30
autopilot schedule --once
```

`webdriver-manager` fetches a matching chromedriver on first run. No browser binary is
committed and no driver path is hard-coded.

### What each run leaves behind

1. **Structured JSON logs** on stdout — one line per step, every line stamped with the run id
2. **A SQLite row per run** in `autopilot.db`, plus one row per record
3. **CSV and Excel** in `reports/` (only with `--export`)
4. **On failure: a screenshot *and* the full page source** in
   `artifacts/screenshots/<run-id>/failure/`

### Docker

```bash
docker build -t autopilot .
docker run --rm autopilot list-flows
docker run --rm -v "$PWD/reports:/app/reports" autopilot run --flow scrape --max-pages 2 --export
```

Built on a **pinned** `selenium/standalone-chrome:130.0` tag so Chrome and chromedriver are
already version-matched, and run as a non-root user. A floating `:latest` there would mean
the browser under test could change without a single line of this repository changing —
exactly the failure mode that makes a suite mysteriously go red on a Tuesday.

---

## 19. How to extend it

### Add a new flow

Create `src/autopilot/flows/myflow.py`:

```python
"""What this flow does and why."""      # a module docstring is enforced

from __future__ import annotations

from typing import Any

from autopilot.core.context import RunContext
from autopilot.flows.base import BaseFlow, register_flow


@register_flow
class MyFlow(BaseFlow):
    """One-line class summary."""

    name = "myflow"
    description = "Shown by `autopilot list-flows`"

    def execute(self, ctx: RunContext) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Do the work.

        Args:
            ctx: The active run context.

        Returns:
            A (records, metrics) pair.
        """
        page = SomePage(ctx.driver, self.config)
        page.open()
        ctx.step("myflow.opened", url=page.current_url)

        records = [{"field": "value"}]
        metrics = {"count": len(records)}
        return records, metrics
```

Then add the import to `flows/__init__.py` so the registry is populated, and add a
`myflow:` block under `flows:` in `configs/default.yaml`.

That is all. The CLI picks it up automatically (`--flow` choices come from
`available_flows()`), retries and logging and persistence are inherited, and the scheduler
can run it.

**Do not** catch your own exceptions to return a "failed" result — `BaseFlow.run` does that
for you, and doing it yourself skips the artifact capture.

### Add a new page object

```python
class MyPage(BasePage):
    """What page this is."""

    BASE_URL = "https://approved-site.example.com"
    PATH = "/some/path"

    SUBMIT_BUTTON: Locator = (By.ID, "submit")
    RESULT_TEXT:   Locator = (By.CSS_SELECTOR, ".result")

    def submit_and_read(self) -> str:
        """Submit the form and return the result text."""
        self.click(self.SUBMIT_BUTTON)
        return self.text_of(self.RESULT_TEXT)
```

Rules to respect, all test-enforced:

- Inherit from `BasePage`. Never create a driver.
- Locators as class constants, typed `Locator`.
- If a selector already exists in another page class, **extract a shared component** rather
  than duplicating it.
- Only use approved target domains.
- Never call `driver.get()` directly — use `open()`, which applies robots and rate limiting.
- Module docstring required.

### Add a new notifier (e.g. Slack)

```python
class SlackNotifier(Notifier):
    """Post notifications to a Slack channel."""

    name = "slack"

    def send(self, message: Message) -> bool:
        webhook = self.config.credential("SLACK_WEBHOOK_URL")
        ...
        return True
```

Add one line to `NOTIFIERS` in `notify/__init__.py`, then set `notify.backend: slack` in
the YAML. **No flow changes.**

### Change a setting

Edit `configs/default.yaml`, or override at the command line:

```bash
AUTOPILOT_WAITS__DEFAULT_TIMEOUT=30 autopilot run --flow scrape
```

Adding a genuinely *new* setting to a strict section means adding a field to the relevant
dataclass in `core/config.py` — otherwise the validator will reject it as unknown. Adding a
new *flow* setting needs no code change at all: the `flows:` section is free-form.

---

## 20. Troubleshooting

| Symptom | Likely cause and fix |
| ------- | -------------------- |
| `ConfigError: Unknown key(s) in section 'browser': ['headles']` | A typo in `configs/default.yaml`. The message lists the valid keys. |
| `ConfigError: browser.implicit_wait must be 0` | Someone set a non-zero implicit wait. It must stay 0 — see [rule 1](#rule-1--no-timesleep-for-synchronisation). |
| `ConfigError: Missing credential 'SAUCEDEMO_USERNAME'` | You have no `.env`. Copy `.env.example` to `.env`. |
| `ElementNotFoundError: Timed out after 10s waiting for visibility of locator (...)` | Either the page is genuinely slow (raise `waits.default_timeout`) or the site changed and the selector no longer matches. **Open the saved `page_source.html` to tell which.** |
| Exit code `2` with no flow output | The command could not run at all — configuration, bad usage, or an unknown flow. |
| Exit code `1` | The flow ran and failed. Check `artifacts/screenshots/<run-id>/failure/`. |
| `driver.webdriver_manager_unavailable` in the logs | Network or proxy problem fetching chromedriver. The run continues via Selenium Manager if a binary is cached. |
| The e2e tests all skip | No Chrome or Edge found. This is intentional, not a failure. |
| `robots.txt disallows fetching ...` | The site asked bots not to fetch that path. Do not work around it. |
| A scheduled job never seems to run | Check the logs for `scheduler.job_registered` at startup, then `scheduler.job_failed`. Jobs never crash the scheduler — they log and return. |

### How to debug a failing flow

1. **Run it visibly:** `autopilot run --flow X --no-headless` and watch what happens.
2. **Read the JSON log.** Every step is a line. Find the last `page.open` / `page.click`
   before the failure — that is where it got to.
3. **Open the artifacts.** `artifacts/screenshots/<run-id>/failure/screenshot.png` shows
   what the browser saw; `page_source.html` lets you search for the element you expected.
4. **Turn up the verbosity:** `autopilot --log-level DEBUG run --flow X`.
5. **Raise the timeout** if it is genuinely slow:
   `AUTOPILOT_WAITS__DEFAULT_TIMEOUT=30 autopilot run --flow X`.

---

## 21. A suggested reading order

You will understand this codebase fastest by reading it in dependency order — bottom of the
stack first, so nothing references something you have not seen.

### Session 1 — the rules and the shape (about 30 minutes)

1. `CLAUDE.md` — the binding rules. Everything else makes sense once you know these.
2. `configs/default.yaml` — every knob the system has, with comments.
3. `src/autopilot/core/exceptions.py` — 83 lines, the whole error vocabulary.

### Session 2 — the infrastructure (about an hour)

4. `src/autopilot/core/config.py` — start with the dataclasses at the top, then `Config.load`.
5. `src/autopilot/core/waits.py` — read `until()` first, then skim the named helpers.
6. `src/autopilot/core/driver.py` — `create()` and `session()`.
7. `src/autopilot/core/context.py` — `__enter__`, `__exit__`, `capture_artifacts`.
8. `src/autopilot/core/retry.py` and `core/politeness.py` — the two legal sleeps.

### Session 3 — pages and flows (about an hour)

9. `src/autopilot/pages/base.py` — the interaction vocabulary everything else uses.
10. `src/autopilot/pages/saucedemo.py` — the simplest real page objects.
11. `src/autopilot/flows/base.py` — `FlowResult`, `BaseFlow.run`, the registry.
12. `src/autopilot/flows/login.py` — 91 lines, the smallest complete flow.
13. `src/autopilot/flows/scrape.py` — then `pages/books.py` for `iter_pages`.

### Session 4 — the edges (about 45 minutes)

14. `src/autopilot/runner.py` — 102 lines, the keystone.
15. `src/autopilot/cli.py` — argument parsing and the exit-code contract.
16. `src/autopilot/storage/` — `models.py`, then `repository.py`, then `normalise.py`, then `exporters.py`.
17. `src/autopilot/notify/base.py` — the ABC pattern in miniature.
18. `src/autopilot/flows/monitor.py` — the most sophisticated flow; save it for last.

### Session 5 — how it is kept honest

19. `tests/unit/test_conventions.py` — the rules as executable checks.
20. `HARDENING.md` — real bugs found in review, and how each was fixed. The single most
    instructive file in the repository for understanding *why* the design is what it is.
21. `tests/e2e/conftest.py` — how a test suite skips gracefully.

### The five ideas worth taking away

Whatever else you forget, these transfer to any project:

1. **Put every selector in one place per page.** When the site changes, one file changes.
2. **Never sleep to wait for a page.** Wait for the *condition*, and it returns the moment
   it is true.
3. **A failure is a result.** Record it, with evidence, next to the successes — then
   "it has failed every night this week" is a query, not an investigation.
4. **Enforce your conventions with tests.** A rule in a document is a suggestion. A rule
   with a test is a constraint.
5. **One code path, however it was triggered.** The scheduled run and the interactive run
   go through the same function, so they cannot drift apart.

---

*Generated from a full read of the source. If a detail here ever contradicts the code, the
code is right — and the drift is worth fixing in both places.*
