# TASKS.md — AutoPilot

Ordered checklist. Do the **first unchecked item only**, then test, lint, commit, tick.
Each item names its own acceptance criterion. Do not reorder; later items depend on earlier
ones.

---

- [x] **1. Scaffold the package and tooling.**
  `pyproject.toml` (setuptools, src layout, `autopilot` console script), `requirements.txt`,
  `requirements-dev.txt`, `setup.cfg` for flake8, `mypy.ini`, `pytest.ini` with the `e2e`
  marker registered, `.gitignore` (`.env`, `artifacts/`, `reports/`, `*.db`, `__pycache__`),
  `.env.example`, and empty `__init__.py` for every subpackage.
  **Acceptance:** `pip install -e .` succeeds and `python -c "import autopilot"` works.

- [x] **2. Exceptions and structured JSON logging.**
  `core/exceptions.py` and `core/logging.py` per SPEC 1.7 and 1.2.
  **Acceptance:** a unit test asserts every emitted line is valid JSON and carries
  `run_id`, `event` and `level`; `extra` fields survive into the payload.

- [x] **3. Config loader.**
  `core/config.py` per SPEC 1.1: dataclasses, YAML load, `.env` overlay, `AUTOPILOT_*`
  env mapping, `window_size` parsing, validation.
  **Acceptance:** tests cover defaults, YAML override, env override precedence, a bad
  `window_size`, an unknown key, and `implicit_wait != 0` all raising `ConfigError`.

- [x] **4. `configs/default.yaml`.**
  Every section from SPEC 1.1 plus a `schedules:` block and a `notify:` block.
  **Acceptance:** `Config.load("configs/default.yaml")` round-trips with no error and a
  test asserts the shipped file stays loadable.

- [x] **5. Driver factory.**
  `core/driver.py` per SPEC 1.3.
  **Acceptance:** unit tests patch `webdriver.Chrome` and assert the options contain
  `--headless=new`, the window size and the user agent; that `implicitly_wait(0)` is called;
  that a `webdriver-manager` failure falls back to Selenium Manager; and that an unknown
  browser name raises `ConfigError`.

- [x] **6. Wait helper.**
  `core/waits.py` per SPEC 1.4.
  **Acceptance:** tests use a mocked `WebDriverWait` to prove each helper passes the right
  `expected_conditions` and that a `TimeoutException` becomes an `ElementNotFoundError`
  naming the locator.

- [x] **7. Retry decorator.**
  `core/retry.py` per SPEC 1.5.
  **Acceptance:** tests prove it retries the listed exceptions, gives up after `attempts`,
  re-raises the original exception, does **not** retry a non-retryable exception, and that
  the computed delays grow exponentially and are capped at `max_delay` (`time.sleep`
  patched — the test must never actually sleep).

- [x] **8. RunContext.**
  `core/context.py` per SPEC 1.6.
  **Acceptance:** tests prove the driver is quit on success **and** on exception, that a
  screenshot and page source are written to `artifacts/screenshots/<run_id>/` when a flow
  raises, and that the original exception still propagates.

- [x] **9. BasePage.**
  `pages/base.py` per SPEC 2.1, plus the `Locator` type alias.
  **Acceptance:** tests with a mocked driver cover `open`, `click`, `type_text`, `text_of`,
  `is_visible` returning `False` on timeout, dropdown selection, checkbox `check` skipping
  an already-checked box, file upload, and the stale-element retry path in `click`.

- [x] **10. saucedemo page objects.**
  `pages/saucedemo.py`: `LoginPage`, `InventoryPage`, `CartPage`, `CheckoutPage` per SPEC 2.2.
  **Acceptance:** unit tests with a mocked driver cover login submission, error text
  extraction, product listing, add-to-cart by name, cart count parsing, and the checkout
  form fill. No `driver.find_element` outside these classes.

- [x] **11. BaseFlow, FlowResult and the flow registry.**
  `flows/base.py` per SPEC 3.
  **Acceptance:** tests prove `FlowResult` serialises to a dict, that a raising flow is
  wrapped into a `FlowError` with status `failed`, and that the registry resolves every
  flow name.

- [x] **12. LoginFlow + tests.**
  `flows/login.py` — valid, invalid and locked-out outcomes.
  **Acceptance:** three unit tests, one per outcome, with page objects mocked.

- [x] **13. PurchaseFlow + tests.**
  `flows/purchase.py` — add N items, checkout, assert the confirmation.
  **Acceptance:** tests cover the happy path, a missing confirmation raising `FlowError`,
  and requesting more items than the inventory holds.

- [x] **14. books.toscrape page objects.**
  `pages/books.py`: `CatalogPage`, `ProductPage`, `PaginationPage` per SPEC 2.3, including
  the rating word -> integer mapping and price string -> float parsing.
  **Acceptance:** tests cover record extraction from a mocked card list, the rating map,
  price parsing (including a mangled price), `has_next` at the last page, and `page_count`.

- [x] **15. ScrapeCatalogFlow with pagination.**
  `flows/scrape.py` per SPEC 3.3, with `max_pages` and `politeness.request_delay`.
  **Acceptance:** tests prove it walks every page until `has_next()` is false, respects
  `max_pages`, aggregates all records, and contains **no** `time.sleep` used as a wait.

- [x] **16. pandas normalisation.**
  `storage/normalise.py` per SPEC 4.
  **Acceptance:** tests prove the column order is stable, prices become floats, ratings
  become ints, an empty record list yields an empty DataFrame with the right columns, and
  the module contains no `iterrows` / `.apply(axis=1)`.

- [x] **17. SQLite storage.**
  `storage/models.py` and `storage/repository.py` per SPEC 4.
  **Acceptance:** tests against an in-memory SQLite prove `save_run` writes one `runs` row
  and N `records` rows, `latest_snapshot` returns the newest run's records, and
  `runs_for` orders newest first.

- [x] **18. CSV and Excel exporters.**
  `storage/exporters.py` per SPEC 4.
  **Acceptance:** tests write to a `tmp_path`, read the CSV back with pandas, and open the
  workbook with `openpyxl` to assert the frozen header row and the bold header style.

- [ ] **19. FormFlow and the demoqa page object.**
  `pages/demoqa.py` and `flows/form.py` per SPEC 2.4 and 3.4 — dropdowns, checkboxes, date
  picker, file upload.
  **Acceptance:** tests cover the full fill sequence with a mocked page, the confirmation
  round-trip, and uploading a missing file raising `FlowError`.

- [ ] **20. MonitorFlow with snapshot diffing.**
  `flows/monitor.py` per SPEC 3.5 — `diff_snapshots(old, new)` returning added / removed /
  changed.
  **Acceptance:** tests cover a first run with no prior snapshot, no change, an added
  record, a removed record, and a price change; and that a non-empty diff triggers exactly
  one notifier call.

- [ ] **21. Notifiers.**
  `notify/base.py`, `notify/console.py`, `notify/email.py`, `get_notifier` registry.
  **Acceptance:** tests patch `smtplib.SMTP` and assert the message is multipart, the body
  is HTML, the CSV attachment is present, credentials come from config, and an SMTP error
  raises `NotificationError`. `get_notifier` raises on an unknown name.

- [ ] **22. APScheduler scheduling.**
  `core/scheduler.py` per SPEC 5.
  **Acceptance:** tests build a scheduler from a YAML `schedules:` block and assert cron and
  interval triggers are registered with the right args, that `--once` path runs each job
  immediately, and that a raising job is logged without killing the scheduler.

- [ ] **23. CLI.**
  `cli.py` and `__main__.py` per SPEC 6 — `run`, `list-flows`, `schedule`, `report`.
  **Acceptance:** tests invoke `main(argv)` directly and assert exit code 0 on success, 1 on
  flow failure, 2 on bad usage; `list-flows` prints every registered flow.

- [ ] **24. Dockerfile and .dockerignore.**
  Based on `selenium/standalone-chrome`, installing the package and running the CLI.
  **Acceptance:** the Dockerfile lints clean by inspection, pins a base image tag, runs as a
  non-root user and sets `PYTHONUNBUFFERED=1`.

- [ ] **25. GitHub Actions CI.**
  `.github/workflows/ci.yml`: `black --check`, `flake8`, `mypy src`,
  `pytest -m "not e2e" --cov --cov-fail-under=85`, then a separate e2e job in headless
  Chrome.
  **Acceptance:** the workflow parses as valid YAML in a test and contains all five steps.

- [ ] **26. E2E test suite.**
  `tests/e2e/` — real headless browser tests for login, purchase, and a bounded catalogue
  scrape, all marked `@pytest.mark.e2e` and skipped automatically when no browser is present.
  **Acceptance:** `pytest -m "not e2e"` never launches a browser; `pytest -m e2e` collects
  the suite.

- [ ] **27. README.**
  Architecture diagram, flow table, install/run instructions, CLI reference, the design
  rationale for the Page Object Model and explicit waits, and a demo GIF placeholder.
  **Acceptance:** every command in the README has been run and works as printed.
