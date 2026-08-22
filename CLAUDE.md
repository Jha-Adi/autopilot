# CLAUDE.md — AutoPilot

**AutoPilot** is a Python browser-automation bot built on Selenium. The rules below are
**binding on every future change**. A change that breaks one of them is a review-blocking
bug, not a style preference. When a rule and a convenience are in conflict, the rule wins.

---

## 1. Stack

Pinned, non-negotiable without an explicit decision recorded in this file:

| Concern            | Choice                                          |
| ------------------ | ----------------------------------------------- |
| Language           | Python **3.11+**                                |
| Browser automation | **Selenium 4.x** (W3C `Service`/`Options` API)  |
| Driver binaries    | **`webdriver-manager`** — never a checked-in binary, never a hard-coded path |
| Data               | **pandas**                                      |
| Persistence        | **SQLAlchemy 2.x + SQLite**                     |
| Scheduling         | **APScheduler**                                 |
| Config             | **PyYAML** + `python-dotenv`                    |
| Tests              | **pytest**, `pytest-mock`, `pytest-cov`         |
| Excel export       | `openpyxl`                                      |

---

## 2. Layout

```
src/autopilot/
  pages/     Page Objects — one class per page, locators as class constants
  flows/     Multi-step business tasks composed from page objects
  core/      driver factory, waits, retries, config, logging, run context
  storage/   SQLAlchemy models, repository, CSV/Excel exporters
  notify/    Notifier ABC + concrete notifiers (email, console)
tests/unit/  WebDriver fully mocked — no browser, no network
tests/e2e/   Real headless browser, every test marked @pytest.mark.e2e
configs/     YAML run configuration
artifacts/screenshots/   Failure artifacts, gitignored
reports/     CSV/Excel output, gitignored
```

`src/` layout with an installable package (`pip install -e .`). Tests import
`autopilot.*`, never by relative path gymnastics.

---

## 3. Page Object Model is mandatory

- An abstract `BasePage` owns the driver plus the common waits and navigation.
- **Every page is a `BasePage` subclass.** Locators are class-level constants of the form
  `LOGIN_BUTTON: Locator = (By.ID, "login-button")`.
- **No raw `driver.find_element` / `driver.find_elements` calls outside a page class.**
  This is a review-blocking bug. Flows talk to page objects; page objects talk to the driver.
- A locator lives in exactly one page class. Duplicating the same selector across two pages
  is a bug — extract a shared component page instead.

---

## 4. No `time.sleep` for synchronisation. Ever.

- Synchronisation is **only** `WebDriverWait` + `expected_conditions`.
- `time.sleep` is permitted in exactly **two** places, and neither of them is waiting for
  a page:
  1. `core/retry.py` - spacing out retry attempts (exponential backoff).
  2. `core/politeness.py` - rate limiting our own request rate against a target site.

  Both are *deliberate delays we owe someone else*, not guesses about how long the browser
  will take. The rule being enforced is "never sleep to wait for the page"; the audit in
  `tests/unit/test_conventions.py` holds the allowlist to exactly these two modules, so
  adding a third requires editing this file first.
- **Never mix implicit and explicit waits.** The implicit wait is set to `0` in the driver
  factory and stays there — mixing the two produces unpredictable, compounding timeouts.

---

## 5. Every flow is retryable and leaves evidence

- Exponential backoff with jitter on `TimeoutException`,
  `StaleElementReferenceException` and `WebDriverException`.
- On failure: save a screenshot **and** the full page source to
  `artifacts/screenshots/<run-id>/`.
- Structured **JSON logging**, one line per step, every line stamped with the run id.

---

## 6. Driver discipline

- Chrome runs **headless by default**; window size and user agent are configurable.
- The driver is created **only** by the `core/driver.py` factory. No `webdriver.Chrome()`
  anywhere else in the codebase.
- The driver is **always** closed by a context manager, including on exception. A code path
  that can leak a driver is a bug.

---

## 7. Targets and secrets

- Only automation-legal targets: `the-internet.herokuapp.com`, `saucedemo.com`,
  `books.toscrape.com`, `quotes.toscrape.com`, `demoqa.com`.
- **Never automate a site whose terms forbid it.** Respect `robots.txt` and rate-limit
  requests between page loads.
- **Never store real credentials in the repo.** Secrets come from `.env` via
  `python-dotenv`; `.env` is gitignored and `.env.example` holds placeholders only.
  Demo credentials for saucedemo.com are public fixtures, but they still load through the
  config layer — never inlined in a flow.

---

## 8. Code quality

- Type hints and **Google-style docstrings** everywhere.
- `black` (line length **100**), `flake8`, `mypy src` must all be clean.
- **Conventional Commits.** One commit per completed checklist item.

---

## 9. Testing

**No feature is done without tests.** Target: **45+ tests, 85%+ coverage.**

- Unit tests mock the WebDriver **entirely** — they must pass with no browser installed
  and no network.
- e2e tests are marked `@pytest.mark.e2e` and drive a real headless browser. They are
  excluded from the coverage gate (`pytest -m "not e2e"`) and run as a separate CI job.
- **Never delete, skip or weaken a test to get a green run.** Fix the code.
