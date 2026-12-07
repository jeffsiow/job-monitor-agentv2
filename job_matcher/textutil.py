"""Small, dependency-light text helpers shared by fetchers, scoring and the cache."""
import hashlib
import re

from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Normalisation / ids
# ---------------------------------------------------------------------------


def clean_string(text):
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip().lower()


def normalize_url(url):
    if not url:
        return ""
    url = url.split("?")[0].split("#")[0]
    return url.rstrip("/").lower()


def make_job_id(source_name, title, url, company=""):
    """Job id. NOTE: deliberately unchanged from v1 so existing jobs_cache.json
    statuses (interested / applied / dismissed) keep matching."""
    raw = "|".join([clean_string(source_name), clean_string(company), clean_string(title), normalize_url(url)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def html_to_text(html, max_chars=None):
    """Visible text of an HTML fragment, whitespace-collapsed."""
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    return text[:max_chars] if max_chars else text


# ---------------------------------------------------------------------------
# "Is this string plausibly a job title?"
#
# Generic career-page scraping picks up a lot of non-job text (CTA buttons,
# language switchers, office locations). v1's cache shows e.g. "Read More" x68,
# a city name x23, "Apply" with an emoji x12. These rules reject that class of
# junk before it is ever scored or stored.
# ---------------------------------------------------------------------------

NAV_TEXT_BLACKLIST = {
    "leadership", "about", "about us", "contact", "contact us", "careers", "career",
    "company", "capabilities", "solutions", "solutions overview", "documentation",
    "glossary", "transportation", "manufacturing", "utilities", "federal", "experience",
    "delivery", "our leadership", "find a partner", "partners", "generative ai",
    "ai overview", "search", "apply", "apply now", "apply here", "apply today",
    "home", "sign in", "sign up", "log in", "login",
    "privacy policy", "terms", "cookie policy", "cookie settings", "manage cookies",
    "français", "english", "deutsch", "português", "nederlands", "italiano", "español",
    "our story", "our mission", "press", "news", "blog", "events", "resources",
}

# Button / link labels that point at a posting but are not its title.
CTA_RE = re.compile(
    r"^\W*(read more|view( job| role| details| posting| opening| all)?|learn more|"
    r"apply( now| here| today)?|more info(rmation)?|see (details|more|all)|details|show more|"
    r"skip\b.*|explore\b.*|search\b.*|browse\b.*|find (your|a|the|an)\b.*|join (us|our|the)\b.*|discover\b.*)\W*$",
    re.IGNORECASE,
)

ROLE_WORDS = [
    "engineer", "engineering", "manager", "developer", "architect", "scientist", "lead", "leader",
    "director", "specialist", "technician", "consultant", "analyst", "coordinator", "officer",
    "programmer", "administrator", "supervisor", "advisor", "adviser", "associate", "executive",
    "representative", "designer", "strategist", "expert", "president", "head", "controller",
    "accountant", "counsel", "planner", "superintendent", "foreperson", "journeyperson",
    "journeyman", "inspector", "operator", "intern", "owner", "partner", "writer", "recruiter",
    "researcher", "scheduler", "estimator", "buyer", "assistant", "clerk", "specialist",
    "technologist", "lawyer", "paralegal", "mechanic", "electrician", "trainer", "instructor",
    "auditor", "underwriter", "producer", "evangelist", "champion", "principal", "fellow",
]
ROLE_RE = re.compile(r"\b(?:" + "|".join(sorted(set(ROLE_WORDS), key=len, reverse=True)) + r")\b", re.IGNORECASE)


def has_role_word(text):
    return bool(ROLE_RE.search(text or ""))


def is_cta_text(text):
    return bool(CTA_RE.match(text or ""))


def is_plausible_title(title, strict=False):
    """strict=True (used for scraped anchors): additionally require a role word
    or at least three words, which rejects bare place names such as 'Glen Allen'."""
    if not title:
        return False
    t = clean_string(title)
    if len(t) < 4 or len(t) > 160:
        return False
    if not re.search(r"[a-z]", t):
        return False
    if t in NAV_TEXT_BLACKLIST or CTA_RE.match(t):
        return False
    words = re.findall(r"\w+", t)  # "Engineer-In-Training" counts as three words
    if len(words) < 2:
        return False
    if re.search(r"\bjobs?$", t) and not has_role_word(t):
        return False  # "Colorado, Denver, & Boulder jobs", "Search jobs"
    if strict and not has_role_word(t) and len(words) < 3:
        return False
    return True
