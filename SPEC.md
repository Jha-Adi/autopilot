# SPEC.md — AutoPilot

Technical specification. Derived from `CLAUDE.md`; where the two disagree, `CLAUDE.md` wins.

---

## 1. Core (`src/autopilot/core/`)

### 1.1 `config.py` — `Config`

Loads layered configuration and exposes it as frozen dataclasses.

- `Config.load(path: Path | str | None = None) -> Config` reads a YAML file, then overlays
  environment variables loaded from `.env` by `python-dotenv`.
- Precedence, lowest to highest: **built-in defaults -> YAML -> .env -> real environment**.
- Env keys are prefixed `AUTOPILOT_` and map to a dotted path:
  `AUTOPILOT_BROWSER__HEADLESS=false` sets `browser.headless`.
- Sections:
  - `browser`: `name` (`chrome` | `edge`), `headless` (bool), `window_size` (`WxH`),
    `user_agent` (str | None), `download_dir` (path), `page_load_timeout` (s),
    `implicit_wait` (**must be 0** — validated, raises `ConfigError` otherwise).
  - `waits`: `default_timeout`, `poll_frequency`.
  - `retry`: `attempts`, `base_delay`, `max_delay`, `jitter`.
  - `paths`: `artifacts`, `reports`, `database_url`.
  - `politeness`: `request_delay` (seconds between page loads), `respect_robots` (bool).
  - `credentials`: resolved from `.env` only — `SAUCEDEMO_USERNAME`, `SAUCEDEMO_PASSWORD`,
    SMTP settings. A missing credential raises `ConfigError` **at use time**, not import time.
- Raises `ConfigError` on unknown keys, bad types and an unparseable `window_size`.

### 1.2 `logging.py` — structured JSON logs

- `configure_logging(level, run_id, log_file=None)` installs a `JsonFormatter` emitting one
  JSON object per line: `timestamp`, `level`, `run_id`, `event`, `logger`, plus any `extra`
  fields.
- `get_logger(name) -> LoggerAdapter` binds the current run id automatically.
- `log_step(logger, event, **fields)` is the single call sites use, so every step line has a
  consistent shape.

### 1.3 `driver.py` — `DriverFactory`

- `DriverFactory(config).create() -> WebDriver`.
- Builds `ChromeOptions` (or `EdgeOptions`): `--headless=new`, `--no-sandbox`,
  `--disable-dev-shm-usage`, `--disable-gpu`, `--window-size=W,H`, optional
  `--user-agent=...`, and `prefs` for `download.default_directory`.
- Resolves the driver binary through `webdriver-manager`, falling back to Selenium Manager
  when `webdriver-manager` cannot reach the network.
- Sets `implicitly_wait(0)` and `set_page_load_timeout(...)` on every driver it returns.
- **The only module in the codebase permitted to instantiate a WebDriver.**

### 1.4 `waits.py` — `WaitHelper`

Thin, typed wrapper over `WebDriverWait` + `expected_conditions`. One method per condition
the project actually uses, so no call site constructs a `WebDriverWait` itself:

`visible`, `present`, `all_present`, `all_visible`, `clickable`, `invisible`, `text_in`,
`title_contains`, `url_contains`, `stale`, `frame_and_switch`, `alert`, `custom(fn)`.

Every method takes an optional `timeout` overriding `waits.default_timeout` and raises
`ElementNotFoundError` (wrapping `TimeoutException`) with the locator in the message.

### 1.5 `retry.py` — `@retry`

- Decorator: `retry(attempts=3, base_delay=0.5, max_delay=8.0, jitter=0.1, exceptions=RETRYABLE)`.
- `RETRYABLE = (TimeoutException, StaleElementReferenceException, WebDriverException,
  ElementNotFoundError)`.
- Exponential backoff `base_delay * 2 ** (n - 1)`, capped at `max_delay`, plus uniform
  jitter. **The only `time.sleep` in the codebase lives here.**
- Logs every retry as a structured line; re-raises the final exception unchanged.
- Works on both plain functions and methods; preserves `functools.wraps` metadata.

### 1.6 `context.py` — `RunContext`

Context manager that owns a run end to end.

- On enter: stamps a `run_id` (`uuid4().hex[:12]`), configures logging, creates the driver
  via `DriverFactory`, records `started_at`.
- On exit: if an exception escaped, captures a **screenshot** and the **full page source**
  into `artifacts/screenshots/<run_id>/`, logs the failure, then **always** quits the driver
  — success or failure, and it never swallows the original exception.
- Exposes `.driver`, `.run_id`, `.config`, `.log`, `.capture_artifacts(label)`.

### 1.7 `exceptions.py`

`AutoPilotError` base; `ConfigError`, `ElementNotFoundError`, `FlowError`, `StorageError`,
`NotificationError`.

---

## 2. Page Objects (`src/autopilot/pages/`)

### 2.1 `BasePage` (abstract)

Constructor takes `(driver, config)` and builds its own `WaitHelper`. Abstract attributes
`BASE_URL: str` and `PATH: str` (relative URL).

Methods: `open(**query)`, `wait_for(locator)`, `click(locator)`, `type_text(locator, text,
clear=True)`, `text_of(locator)`, `texts_of(locator)`, `is_visible(locator, timeout)`,
`select_dropdown(locator, value=None, text=None, index=None)`, `check(locator)`,
`upload_file(locator, path)`, `scroll_into_view(locator)`, `screenshot(path)`,
`page_source`, `current_url`, `title`.

`click` and `type_text` are stale-safe: they re-locate and retry once on
`StaleElementReferenceException`.

### 2.2 saucedemo.com

| Class           | Responsibility |
| --------------- | -------------- |
| `LoginPage`     | `login(user, password)`, `error_message()`, `is_error_visible()` |
| `InventoryPage` | `product_names()`, `product_prices()`, `add_to_cart(name)`, `cart_count()`, `open_cart()`, `sort_by(option)` |
| `CartPage`      | `items()`, `remove(name)`, `checkout()` |
| `CheckoutPage`  | `fill_information(first, last, postal)`, `continue_to_overview()`, `finish()`, `confirmation_text()`, `summary_total()` |

### 2.3 books.toscrape.com

| Class            | Responsibility |
| ---------------- | -------------- |
| `CatalogPage`    | `book_cards()`, `titles()`, `prices()`, `ratings()`, `availability()`, `records()`, `open_book(index)` |
| `ProductPage`    | `title()`, `price()`, `rating()`, `availability_count()`, `upc()`, `description()` |
| `PaginationPage` | `has_next()`, `next_page()`, `current_page()`, `page_count()`, `iter_pages(max_pages)` |

### 2.4 demoqa.com

`PracticeFormPage` — the multi-field form: text inputs, gender radio, date picker, subjects
autocomplete, hobbies checkboxes, file upload, state/city dropdowns, submit, and
`confirmation_rows()` returning the modal label -> value dict.

---

## 3. Flows (`src/autopilot/flows/`)

All flows subclass `BaseFlow` — `name`, `description`, `run(ctx) -> FlowResult`, wrapped in
`@retry`, each step logged. `FlowResult` is a dataclass: `flow`, `run_id`, `status`,
`records: list[dict]`, `metrics: dict`, `started_at`, `finished_at`, `error`.

1. **`LoginFlow`** — logs in to saucedemo. Handles three outcomes explicitly: valid,
   invalid credentials, and the locked-out user. Returns the outcome plus the error text.
2. **`PurchaseFlow`** — adds N items to the cart, checks out, and asserts the order
   confirmation. Records each item and the order total; fails loudly if the confirmation
   text is missing.
3. **`ScrapeCatalogFlow`** — paginates the **full** books.toscrape catalogue (1000 books
   across 50 pages), extracting title / price / rating / availability into a `DataFrame`.
   Honours `politeness.request_delay` between pages and a `max_pages` cap.
4. **`FormFlow`** — fills and submits the demoqa practice form: text fields, dropdowns,
   checkboxes, date picker and file upload. Verifies the confirmation modal echoes what was
   submitted.
5. **`MonitorFlow`** — re-runs a scrape, diffs it against the last stored snapshot (added /
   removed / price-changed), persists the new snapshot, and emits alerts through the
   `Notifier` when the diff is non-empty.

A `FLOWS` registry maps names to classes so the CLI never grows an `if/elif` chain.

---

## 4. Storage & output (`src/autopilot/storage/`)

- `models.py` — SQLAlchemy 2.0 declarative models:
  - `runs`: `id`, `run_id`, `flow`, `status`, `started_at`, `finished_at`, `record_count`,
    `error`.
  - `records`: `id`, `run_id` (FK -> `runs.run_id`), `key` (indexed, used for diffing),
    `payload` (JSON), `created_at`.
- `repository.py` — `Repository(database_url)`: `init_db()`, `save_run(result)`,
  `latest_snapshot(flow)`, `records_for(run_id)`, `runs_for(flow, limit)`.
- `normalise.py` — `to_dataframe(records) -> pd.DataFrame` with a stable column order,
  coerced dtypes (prices -> float, ratings -> int) and **no row-wise Python loops**.
- `exporters.py` — `to_csv(df, path)` and `to_excel(df, path)`; Excel gets a frozen header
  row, auto-width columns, a bold header style and a number format on price columns.

---

## 5. Scheduling & alerts

- `core/scheduler.py` — `build_scheduler(config)` reads a `schedules:` block from YAML and
  registers APScheduler `cron` or `interval` jobs against named flows. `--once` runs every
  configured job immediately for smoke-testing. Jobs log start/finish and never let an
  exception kill the scheduler thread.
- `notify/base.py` — `Notifier` ABC: `send(subject, body, attachments=None)`.
- `notify/email.py` — `EmailNotifier` over `smtplib` with an **HTML** body and the diff
  table attached as CSV. SMTP host / port / user / password come from `.env`.
- `notify/console.py` — `ConsoleNotifier`, the default in tests and dry runs.
- Registry `notify/__init__.py: get_notifier(name, config)` so Telegram or Slack drop in
  later without touching a flow.

---

## 6. CLI (`src/autopilot/cli.py`, entry point `python -m autopilot`)

`argparse` with subcommands:

| Command      | Behaviour |
| ------------ | --------- |
| `run`        | `--flow {login,purchase,scrape,form,monitor}` `--config` `--headless/--no-headless` `--max-pages` `--output` — runs one flow, persists it, prints a summary |
| `list-flows` | Prints the flow registry with descriptions |
| `schedule`   | `--config` `--once` — starts APScheduler from the YAML `schedules:` block |
| `report`     | `--flow` `--run-id` `--format {csv,xlsx}` `--output` — re-exports a stored run |

Exit codes: `0` success, `1` flow failure, `2` bad usage or config.

---

## 7. Non-functional requirements

1. Every run writes **one JSON log line per step**, each carrying the run id.
2. Failure artifacts land in `artifacts/screenshots/<run-id>/` — screenshot **and** page
   source.
3. A full catalogue scrape of **1000+ products** completes with **zero** hard-coded sleeps —
   every synchronisation point is an explicit wait.
4. `pytest -m "not e2e"` passes with **no browser installed** and no network: unit tests mock
   the driver completely.
5. `black --check`, `flake8`, `mypy src` clean.
6. **45+ tests, 85%+ coverage** on `pytest -m "not e2e" --cov`.
7. Docker image builds on `selenium/standalone-chrome`; CI runs lint, then unit tests with
   the coverage gate, then e2e in headless Chrome.
