# Pre-merge hardening audit

A senior-review pass over the whole repository, run once every checklist item in
`TASKS.md` was complete. Findings are ranked by severity; each fix has a regression test in
`tests/unit/test_hardening.py` so the finding cannot come back silently.

---

## Findings

### H1 — Orphaned browser process on a failed driver handshake · **fixed**

`DriverFactory.create()` spawned the browser and *then* configured it:

```python
driver = driver_cls(service=service, options=options)   # real browser process now exists
driver.implicitly_wait(browser.implicit_wait)           # if this raises...
driver.set_page_load_timeout(browser.page_load_timeout)
```

If either configuration call raised — a session that dies during startup, a driver/browser
version mismatch — `create()` propagated the exception with the browser **already running**
and no caller holding a reference. `RunContext.__exit__` does not run in that case, because
`__enter__` never completed. The result is an orphaned `chromedriver` plus the browser it
spawned, per failed attempt: the classic "why does this CI box have 200 chromedriver
processes" failure.

**Fix:** configuration is wrapped so the driver is quit before the exception escapes, while
it is still reachable. Teardown failure does not mask the original error.

**Tests:** `TestNoOrphanedBrowserProcesses` (6 tests), including a guard asserting that
`DriverFactory.create()` is only ever called from `RunContext` and `session()`.

### M1 — The same selector declared by two page classes · **fixed**

`CLAUDE.md` section 3 requires a locator to live in exactly one place. Four were declared
twice:

| Selector | Declared by |
| -------- | ----------- |
| `.inventory_item_name` | `InventoryPage`, `CartPage` |
| `.inventory_item_price` | `InventoryPage`, `CartPage` |
| `[data-test="error"]` | `LoginPage`, `CheckoutPage` |

These are genuinely the same rendered component reused in two places, which is exactly the
case the rule says to solve by extracting a shared component rather than by copying.

**Fix:** `ProductComponent` and `ErrorBannerComponent` in `pages/saucedemo.py`; the page
classes inherit from them. When saucedemo renames one of those classes, one line changes.

**Test:** `TestLocatorHygiene` walks every page class and fails on any selector declared by
two of them. It inspects `vars()` rather than `dir()`, so an *inherited* shared locator is
correctly not counted as a duplicate. Generic tag names scoped to a parent (`td`, `th` —
"the first cell of this row") are exempt, because those are not duplicated selectors.

### M2 — Redundant explicit wait on every page of the catalogue walk · **fixed**

`PaginationPage.iter_pages()` called `has_next()`, then `next_page()`, which called
`has_next()` again before clicking. On the 50-page catalogue that is 50 redundant explicit
waits per run, each capable of costing the full timeout on a slow page.

**Fix:** `iter_pages` clicks the link directly, having just answered the question.
`next_page()` keeps its guard for direct callers.

### L1 — `demoqa.com` serves HTML at `/robots.txt` · **no action**

The site returns its SPA shell rather than a robots file, so it has no machine-readable
crawl policy. `RobotsPolicy` parses the HTML as an empty ruleset and allows the fetch —
the same behaviour every mainstream crawler has, and the same as for `books.toscrape.com`,
which returns 404. Recorded here so the next reader does not mistake it for a bug.

### Missing edge cases · **added**

The audit checklist named six cases. Four already had coverage; two did not.

| Case | Status |
| ---- | ------ |
| Element not present | Already covered — `is_visible` answers `False`, `find_all` returns `[]` |
| Empty catalogue page | Already covered — page 1 empty fails the run, a later empty page is counted |
| Pagination ending early | Already covered — the walk is driven by `has_next()`, not a page count |
| Upload of a missing file | Already covered — `FlowError` before the driver is touched |
| **Network failure mid-flow** | **Added** — dropped connection, DNS failure, page-load timeout |
| **Session timeout** | **Added** — `InvalidSessionIdException`, `NoSuchWindowException`, dead-session artifact capture |

---

## Checks that came back clean

| Check | Result |
| ----- | ------ |
| `sleep` outside the two allow-listed modules | none |
| `find_element` outside `pages/` | none |
| `webdriver.*()` outside `core/driver.py` | none |
| Hard-coded credentials in the working tree | none |
| Credentials anywhere in **git history** | none¹ |
| Implicit/explicit wait mixing | one `implicitly_wait` call, pinned to `0`, validated at config load |
| Flakiness: e2e suite × 5 | **65/65 passed**, 106–114 s per run, zero intermittent failures |
| Orphaned `msedgedriver`/`chromedriver` after those 5 runs | **0** |
| Headless browser processes left behind | **0** |
| Every test file passing in isolation | 20/20 — no hidden cross-file state |
| `pip install -e .` in a clean virtualenv | works; all 5 flows register; console script runs |
| `robots.txt` consulted before navigation | yes — enforced by a test that `driver.get()` exists only in `BasePage.open()` |
| Rate limiting actually delays | yes — measured 0.400 s for a requested 0.4 s gap |

¹ The only credential-shaped string in history is `SAUCEDEMO_PASSWORD=secret_sauce` in
`.env.example`. That is saucedemo's own publicly documented demo password, printed on their
login page, and it is a placeholder in an example file — not a secret. `.env` itself has
never been tracked.

---

## How to re-run this audit

```bash
python scripts/check.py                       # lint, types, unit tests, coverage gate
pytest tests/unit/test_conventions.py -v      # the CLAUDE.md rules, as tests
pytest tests/unit/test_hardening.py -v        # the findings above, as regressions

# flakiness: five consecutive e2e runs
for i in 1 2 3 4 5; do pytest -m e2e -q; done

# orphaned processes (Windows; use pgrep on Linux)
tasklist | grep -iE "chromedriver|msedgedriver"
```
