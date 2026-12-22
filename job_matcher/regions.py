"""Optional hard filter: drop postings located outside Canada and the US.

Matching is by whole word against the posting's location text and its title. A posting is dropped only
when it names an excluded place and nothing that says Canada or the US (so 'London, ON, Canada' and
'Calgary or London, UK' both survive, while 'Remote - Europe' and 'Bangalore, India' go).
"""
from .scoring import has_term

# Countries, regions and unambiguous cities outside Canada/US. Ambiguous names (London, Paris, Perth,
# Birmingham, Cambridge...) are left out on purpose: 'London, ON' is a Canadian job.
EXCLUDE_DEFAULT = [
    "europe", "european union", "emea", "apac", "asia", "latam", "latin america", "middle east", "africa",
    "oceania", "worldwide only",
    "india", "pakistan", "bangladesh", "sri lanka", "nepal", "china", "hong kong", "taiwan", "japan",
    "south korea", "korea", "singapore", "malaysia", "indonesia", "philippines", "vietnam", "thailand",
    "united kingdom", "uk", "england", "scotland", "wales", "northern ireland", "ireland", "germany",
    "france", "netherlands", "belgium", "luxembourg", "switzerland", "austria", "italy", "spain", "portugal",
    "norway", "sweden", "denmark", "finland", "iceland", "poland", "czech republic", "czechia", "slovakia",
    "hungary", "romania", "bulgaria", "greece", "turkey", "ukraine", "serbia", "croatia", "estonia", "latvia",
    "lithuania", "israel", "uae", "united arab emirates", "dubai", "abu dhabi", "saudi arabia", "qatar",
    "kuwait", "bahrain", "oman", "egypt", "south africa", "nigeria", "kenya", "ghana", "morocco",
    "australia", "new zealand", "brazil", "argentina", "chile", "colombia", "peru", "costa rica",
    "bangalore", "bengaluru", "mumbai", "pune", "hyderabad", "chennai", "gurgaon", "gurugram", "noida",
    "delhi", "kolkata", "ahmedabad", "maharashtra", "karnataka", "tamil nadu", "telangana",
    "berlin", "munich", "hamburg", "amsterdam", "rotterdam", "dublin", "madrid", "barcelona", "lisbon",
    "warsaw", "krakow", "bucharest", "prague", "budapest", "vienna", "zurich", "stockholm", "oslo",
    "copenhagen", "helsinki", "tel aviv", "sydney", "melbourne", "tokyo", "shanghai", "beijing",
    "shenzhen", "manila", "jakarta", "bangkok", "ho chi minh", "sao paulo", "buenos aires", "mexico city",
]

# Anything here in the same text keeps the posting.
KEEP_DEFAULT = [
    "canada", "canadian", "united states", "usa", "u.s.", "u.s.a.", "us only",
    "alberta", "british columbia", "saskatchewan", "manitoba", "ontario", "quebec", "nova scotia",
    "new brunswick", "newfoundland", "yukon", "calgary", "edmonton", "vancouver", "toronto", "ottawa",
    "new mexico", "montreal", "winnipeg", "regina", "saskatoon", "halifax",
]


def outside_canada_us(job, lcfg):
    if not lcfg.get("exclude_outside_canada_us"):
        return False
    exclude = EXCLUDE_DEFAULT + list(lcfg.get("exclude_extra") or [])
    keep = KEEP_DEFAULT + list(lcfg.get("keep_extra") or [])
    for text in (job.get("location_text", ""), job.get("title", "")):
        if not text:
            continue
        if any(has_term(text, k) for k in keep):
            return False
    hit_text = " ; ".join(t for t in (job.get("location_text", ""), job.get("title", "")) if t)
    return any(has_term(hit_text, e) for e in exclude)
