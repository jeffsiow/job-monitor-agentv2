"""Workday's public CXS search API (the same endpoint the careers site's own search box calls)."""
from .base import USER_AGENT, http_post, make_job, require

PAGE_SIZE = 20
# Browser-like headers: some Workday tenants throttle the default python-requests identity.
WORKDAY_HEADERS = {
    "Content-Type": "application/json", "Accept": "application/json",
    "User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9",
}


def fetch_workday(cfg, session=None):
    require(cfg, "name", "tenant", "wd_host", "site")
    company = cfg.get("company", cfg["name"])
    tenant, wd_host, site = cfg["tenant"], cfg["wd_host"], cfg["site"]
    locale = cfg.get("locale", "en-US")
    location_ids = cfg.get("location_ids", [])
    max_postings = int(cfg.get("max_postings", 200))

    host = "https://" + tenant + "." + wd_host + ".myworkdayjobs.com"
    api_url = host + "/wday/cxs/" + tenant + "/" + site + "/jobs"
    detail_base = host + "/wday/cxs/" + tenant + "/" + site
    job_base_url = host + "/" + locale + "/" + site

    jobs, offset, total = [], 0, None
    while offset < max_postings:
        payload = {"appliedFacets": {}, "limit": PAGE_SIZE, "offset": offset, "searchText": ""}
        if location_ids:
            payload["appliedFacets"]["locations"] = location_ids
        resp = http_post(api_url, session=session, json=payload, headers=WORKDAY_HEADERS,
                         attempts=int(cfg.get("retries", 6)), backoff=5)  # Workday rate-limits shared CI addresses
        if resp.status_code != 200:
            msg = "Workday (" + cfg["name"] + ") returned status " + str(resp.status_code)
            if offset == 0:
                raise RuntimeError(msg)  # nothing fetched: report a failure, not a silent "0 postings"
            print("[WARN] " + msg + " at offset " + str(offset) + "; keeping the " + str(len(jobs)) + " postings already fetched")
            break
        data = resp.json()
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

    print("[INFO] " + cfg["name"] + " (Workday): Found " + str(len(jobs)) + " postings.")
    return jobs
