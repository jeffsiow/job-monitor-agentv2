"""Workday's public CXS search API (the same endpoint the careers site's own search box calls)."""
import contextlib

from .base import USER_AGENT, http_post, make_job, require

PAGE_SIZE = 20
# Browser-like headers: some Workday tenants throttle the default python-requests identity.
WORKDAY_HEADERS = {
    "Content-Type": "application/json", "Accept": "application/json",
    "User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9",
}


FETCH_IN_PAGE_JS = """async ([url, body]) => {
  const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json', 'Accept': 'application/json'}, body: JSON.stringify(body)});
  let data = null;
  try { data = await r.json(); } catch (e) {}
  return {status: r.status, data: data};
}"""


class BrowserPoster:
    """Sends the same API call from inside a real browser that has opened the careers site first.
    Used when plain HTTP requests are throttled (HTTP 429): the browser's TLS fingerprint and cookies
    look like a normal visitor."""

    def __init__(self, landing_url, wait_seconds=4):
        self.landing_url, self.wait_seconds = landing_url, wait_seconds

    def __enter__(self):
        import time

        from playwright.sync_api import sync_playwright  # lazy import
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True)
        self._page = self._browser.new_page(user_agent=USER_AGENT)
        self._page.goto(self.landing_url, wait_until="domcontentloaded", timeout=45000)
        time.sleep(self.wait_seconds)
        return self

    def __exit__(self, *exc):
        self._browser.close()
        self._pw.stop()

    def post(self, url, payload):
        res = self._page.evaluate(FETCH_IN_PAGE_JS, [url, payload])
        return res["status"], res["data"]


def fetch_workday(cfg, session=None, browser_factory=None):
    require(cfg, "name", "tenant", "wd_host", "site")
    company = cfg.get("company", cfg["name"])
    tenant, wd_host, site = cfg["tenant"], cfg["wd_host"], cfg["site"]
    locale = cfg.get("locale", "en-US")
    # Facet filters exactly as the careers site puts them in its URL, e.g. facets: {locations: [...],
    # jobFamilyGroup: [...], workerSubType: [...]}. location_ids is the older spelling for locations.
    facets = {k: list(v if isinstance(v, (list, tuple)) else [v]) for k, v in (cfg.get("facets") or {}).items()}
    if cfg.get("location_ids"):
        facets.setdefault("locations", list(cfg["location_ids"]))
    max_postings = int(cfg.get("max_postings", 200))

    host = "https://" + tenant + "." + wd_host + ".myworkdayjobs.com"
    api_url = host + "/wday/cxs/" + tenant + "/" + site + "/jobs"
    detail_base = host + "/wday/cxs/" + tenant + "/" + site
    job_base_url = host + "/" + locale + "/" + site

    if browser_factory is None and session is None and cfg.get("browser_fallback", True):
        browser_factory = BrowserPoster
    with contextlib.ExitStack() as stack:
        jobs = _collect(cfg, session, stack, browser_factory, api_url, detail_base, job_base_url, company,
                        facets, max_postings, host + "/" + locale + "/" + site)
    return jobs


def _collect(cfg, session, stack, browser_factory, api_url, detail_base, job_base_url, company, facets, max_postings, landing_url):
    poster = None  # set once we have had to fall back to the browser
    jobs, offset, total = [], 0, None
    while offset < max_postings:
        payload = {"appliedFacets": {}, "limit": PAGE_SIZE, "offset": offset, "searchText": ""}
        payload["appliedFacets"].update(facets)
        if poster is not None:
            status, data = poster.post(api_url, payload)
        else:
            resp = http_post(api_url, session=session, json=payload, headers=WORKDAY_HEADERS,
                             attempts=int(cfg.get("retries", 3)), backoff=5)  # Workday rate-limits shared CI addresses
            status, data = resp.status_code, (resp.json() if resp.status_code == 200 else None)
            if status != 200 and offset == 0 and browser_factory is not None:
                print("[INFO] Workday (" + cfg["name"] + ") returned status " + str(status) + " to plain HTTP; retrying inside a browser")
                poster = stack.enter_context(browser_factory(landing_url))
                status, data = poster.post(api_url, payload)
        if status != 200:
            msg = "Workday (" + cfg["name"] + ") returned status " + str(status)
            if offset == 0:
                raise RuntimeError(msg)  # nothing fetched: report a failure, not a silent "0 postings"
            print("[WARN] " + msg + " at offset " + str(offset) + "; keeping the " + str(len(jobs)) + " postings already fetched")
            break
        postings = data.get("jobPostings", [])
        if not postings:
            break
        if total is None and data.get("total"):
            total = int(data["total"])  # Workday only reports total on the first page
        for item in postings:
            title = (item.get("title") or "").strip()
            path = item.get("externalPath", "")
            location_text = item.get("locationsText") or ""
            if not location_text:
                bullets = item.get("bulletFields") or []
                location_text = bullets[0] if bullets else ""
            jobs.append(make_job(
                cfg, title, job_base_url + path, company, location_text, structured=True,
                detail_json_url=detail_base + path if path else "",
            ))
        offset += PAGE_SIZE
        if total is not None and offset >= total:
            break

    return jobs
