# -*- coding: utf-8 -*-
"""
check_openings.py - daily checker for new PhD openings in multispectral / spectral
imaging (and adjacent fields) at Nordic universities and institutes.

    C:\\ProgramData\\Miniconda3\\python.exe check_openings.py [--no-notify] [--verbose]

Reads public vacancy listings (Varbi, ReachMee, Jobbnorge, Laura, TalentAdore,
Workday, Oracle Recruiting, Emply, SuccessFactors, 50skills and a few university
pages), keeps doctoral positions, matches keywords on title + description and writes

    site/openings.js                 window.OPENINGS_META / window.OPENINGS
    research/openings_state.json     first_seen / last_seen / active per posting
    research/openings_cache/*.json   detail text, fetched once per posting
    logs/openings.log                one summary line per run

Standard library only (Python 3.9). Exit code is 0 even when sources fail;
only an unexpected crash in the script itself exits with 1.
"""

import argparse
import base64
import concurrent.futures as cf
import datetime as dt
import email.utils
import html
import http.client
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

# ---------------------------------------------------------------------------
# Paths and constants
# ---------------------------------------------------------------------------

ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(ROOT, "research", "openings_state.json")
CACHE_DIR = os.path.join(ROOT, "research", "openings_cache")
OUT_PATH = os.path.join(ROOT, "site", "openings.js")
LOG_PATH = os.path.join(ROOT, "logs", "openings.log")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
TIMEOUT = 25                 # seconds per request
RUN_BUDGET = 225             # seconds; detail fetches stop being started after this
HOST_MIN_INTERVAL = 0.35     # seconds between request starts per host (<= ~3/s)
HOST_MAX_CONCURRENT = 3
MAX_BYTES = 8 * 1024 * 1024
DROP_AFTER_DAYS = 60
TEXT_CACHE_CHARS = 30000
DETAIL_MAX_ATTEMPTS = 3
TOAST_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
TOAST_LAUNCH = "http://localhost:5210/#openings"

TODAY = dt.date.today()
T0 = time.monotonic()
VERBOSE = False


def vlog(*a):
    if VERBOSE:
        print(*a, flush=True)


# ---------------------------------------------------------------------------
# Universities (id = slug used by the site)
# ---------------------------------------------------------------------------

UNIS = {
    "aalto-university": ("Aalto University", "Finland"),
    "university-of-helsinki": ("University of Helsinki", "Finland"),
    "university-of-oulu": ("University of Oulu", "Finland"),
    "tampere-university": ("Tampere University", "Finland"),
    "university-of-turku": ("University of Turku", "Finland"),
    "university-of-jyvaskyla": ("University of Jyväskylä", "Finland"),
    "university-of-eastern-finland": ("University of Eastern Finland", "Finland"),
    "lut-university": ("LUT University", "Finland"),
    "abo-akademi-university": ("Åbo Akademi University", "Finland"),
    "vtt": ("VTT Technical Research Centre of Finland", "Finland"),
    "fgi": ("Finnish Geospatial Research Institute (NLS)", "Finland"),
    "kth-royal-institute-of-technology": ("KTH Royal Institute of Technology", "Sweden"),
    "lund-university": ("Lund University", "Sweden"),
    "chalmers-university-of-technology": ("Chalmers University of Technology", "Sweden"),
    "linkoping-university": ("Linköping University", "Sweden"),
    "uppsala-university": ("Uppsala University", "Sweden"),
    "umea-university": ("Umeå University", "Sweden"),
    "stockholm-university": ("Stockholm University", "Sweden"),
    "university-of-gothenburg": ("University of Gothenburg", "Sweden"),
    "swedish-university-of-agricultural-sciences": ("Swedish University of Agricultural Sciences", "Sweden"),
    "lulea-university-of-technology": ("Luleå University of Technology", "Sweden"),
    "mid-sweden-university": ("Mid Sweden University", "Sweden"),
    "halmstad-university": ("Halmstad University", "Sweden"),
    "karolinska-institutet": ("Karolinska Institutet", "Sweden"),
    "norwegian-university-of-science-and-technology": ("NTNU Norwegian University of Science and Technology", "Norway"),
    "university-of-oslo": ("University of Oslo", "Norway"),
    "university-of-bergen": ("University of Bergen", "Norway"),
    "uit-the-arctic-university-of-norway": ("UiT The Arctic University of Norway", "Norway"),
    "norwegian-university-of-life-sciences": ("Norwegian University of Life Sciences (NMBU)", "Norway"),
    "university-of-south-eastern-norway": ("University of South-Eastern Norway", "Norway"),
    "university-of-agder": ("University of Agder", "Norway"),
    "university-of-stavanger": ("University of Stavanger", "Norway"),
    "sintef": ("SINTEF", "Norway"),
    "technical-university-of-denmark": ("Technical University of Denmark (DTU)", "Denmark"),
    "university-of-copenhagen": ("University of Copenhagen", "Denmark"),
    "aarhus-university": ("Aarhus University", "Denmark"),
    "aalborg-university": ("Aalborg University", "Denmark"),
    "university-of-southern-denmark": ("University of Southern Denmark", "Denmark"),
    "university-of-iceland": ("University of Iceland", "Iceland"),
    "reykjavik-university": ("Reykjavik University", "Iceland"),
    # added 2026-11-30 for the ageing, care and dementia topics
    "oslomet": ("OsloMet Oslo Metropolitan University", "Norway"),
    "western-norway-university-of-applied-sciences": ("Western Norway University of Applied Sciences (HVL)", "Norway"),
    "vid-specialized-university": ("VID Specialized University", "Norway"),
    "nord-university": ("Nord University", "Norway"),
    "karlstad-university": ("Karlstad University", "Sweden"),
}

# Organisation names (lower case substrings) -> uni id, for sources that list several employers.
ORG_ALIASES = [
    ("oslomet", "oslomet"), ("oslo metropolitan", "oslomet"), ("storbyuniversitetet", "oslomet"),
    ("western norway university", "western-norway-university-of-applied-sciences"),
    ("høgskulen på vestlandet", "western-norway-university-of-applied-sciences"),
    ("vid specialized", "vid-specialized-university"), ("vid vitenskapelige", "vid-specialized-university"),
    ("nord university", "nord-university"), ("nord universitet", "nord-university"),
    ("ntnu", "norwegian-university-of-science-and-technology"),
    ("norwegian university of science", "norwegian-university-of-science-and-technology"),
    ("university of oslo", "university-of-oslo"), ("universitetet i oslo", "university-of-oslo"),
    ("university of bergen", "university-of-bergen"), ("universitetet i bergen", "university-of-bergen"),
    ("uit the arctic", "uit-the-arctic-university-of-norway"), ("uit norges", "uit-the-arctic-university-of-norway"),
    ("nmbu", "norwegian-university-of-life-sciences"), ("life sciences", "norwegian-university-of-life-sciences"),
    ("south-eastern norway", "university-of-south-eastern-norway"), ("universitetet i sørøst", "university-of-south-eastern-norway"),
    ("university of agder", "university-of-agder"), ("universitetet i agder", "university-of-agder"),
    ("university of stavanger", "university-of-stavanger"), ("universitetet i stavanger", "university-of-stavanger"),
    ("sintef", "sintef"),
    ("national land survey", "fgi"), ("maanmittauslaitos", "fgi"), ("geospatial", "fgi"),
]

JOBBNORGE_EMPLOYERS = {
    688: "norwegian-university-of-science-and-technology",
    1741: "university-of-oslo",
    724: "university-of-bergen",
    617: "uit-the-arctic-university-of-norway",
    800: "norwegian-university-of-life-sciences",
    1596: "university-of-south-eastern-norway",
    1573: "university-of-agder",
    867: "university-of-stavanger",
    2899: "oslomet",
    1750: "western-norway-university-of-applied-sciences",
    1668: "vid-specialized-university",
    1652: "nord-university",
}


def uni_from_org(org):
    o = (org or "").lower()
    for k, uid in ORG_ALIASES:
        if k in o:
            return uid
    return None


# ---------------------------------------------------------------------------
# HTTP: one opener with an extended CA store, per-host throttling, 25 s timeout
# ---------------------------------------------------------------------------

def _ssl_context():
    ctx = ssl.create_default_context()  # Windows certificate store
    # The Windows store only holds roots that Windows has fetched on demand, so
    # add the CA bundles shipped with Python/conda (needed for HARICA/GEANT certs
    # used by most Finnish universities).
    cands = [os.environ.get("SSL_CERT_FILE") or "",
             os.path.join(sys.prefix, "Library", "ssl", "cacert.pem"),
             os.path.join(sys.prefix, "Lib", "site-packages", "certifi", "cacert.pem"),
             os.path.join(sys.prefix, "ssl", "cacert.pem")]
    for c in cands:
        if c and os.path.isfile(c):
            try:
                ctx.load_verify_locations(c)
            except Exception:
                pass
    return ctx


OPENER = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ssl_context()))


class HostGate:
    def __init__(self):
        self.lock = threading.Lock()
        self.next_start = 0.0
        self.sem = threading.Semaphore(HOST_MAX_CONCURRENT)

    def __enter__(self):
        self.sem.acquire()
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_start)
            self.next_start = start + HOST_MIN_INTERVAL
        if start > now:
            time.sleep(start - now)
        return self

    def __exit__(self, *exc):
        self.sem.release()
        return False


_GATES = {}
_GATES_LOCK = threading.Lock()


def _gate(url):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    parts = host.split(".")
    key = ".".join(parts[-2:]) if len(parts) >= 2 else host   # throttle per site (e.g. all *.varbi.com)
    with _GATES_LOCK:
        g = _GATES.get(key)
        if g is None:
            g = _GATES[key] = HostGate()
    return g


class FetchError(Exception):
    pass


def fetch(url, data=None, headers=None, retries=1):
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-GB,en;q=0.9"}
    if headers:
        h.update(headers)
    if isinstance(data, str):
        data = data.encode("utf-8")
    last = None
    for attempt in range(retries + 1):
        try:
            with _gate(url):
                req = urllib.request.Request(url, data=data, headers=h)
                with OPENER.open(req, timeout=TIMEOUT) as r:
                    raw = r.read(MAX_BYTES)
                    charset = r.headers.get_content_charset() or "utf-8"
            try:
                return raw.decode(charset, "replace")
            except LookupError:
                return raw.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            last = "HTTP %d" % e.code
            if e.code >= 500 and attempt < retries:
                time.sleep(2)
                continue
            raise FetchError(last)
        except (socket.timeout, TimeoutError):
            raise FetchError("timeout after %d s" % TIMEOUT)
        except urllib.error.URLError as e:
            reason = e.reason
            if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason):
                raise FetchError("timeout after %d s" % TIMEOUT)
            last = "connection error: %s" % reason
        except (ConnectionError, http.client.HTTPException, ssl.SSLError, OSError) as e:
            last = "connection error: %s" % e
        if attempt < retries:
            time.sleep(2)
    raise FetchError(last or "unknown error")


def fetch_json(url, data=None, headers=None):
    h = {"Accept": "application/json"}
    if headers:
        h.update(headers)
    txt = fetch(url, data=data, headers=h)
    try:
        return json.loads(txt)
    except ValueError:
        raise FetchError("response is not JSON (%d bytes)" % len(txt))


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

class _TextParser(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "head"}
    BLOCK = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr",
             "td", "th", "table", "section", "article", "header", "footer", "dt", "dd", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, d):
        if not self.skip:
            self.parts.append(d)


def html_to_text(s):
    if not s:
        return ""
    if "<" not in s and "&" not in s:
        t = s
    else:
        p = _TextParser()
        try:
            p.feed(s)
            p.close()
            t = "".join(p.parts)
        except Exception:
            t = html.unescape(re.sub(r"<[^>]+>", " ", s))
        if "&" in t:                      # double-escaped feeds (&amp;amp;)
            t = html.unescape(t)
    t = t.replace("\xa0", " ").replace("\u200b", "")
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    t = re.sub(r" *\n[\n ]*", "\n", t)
    return t.strip()


def one_line(s):
    return re.sub(r"\s+", " ", s or "").strip()


def snippet(text, n=300):
    t = one_line(text)
    # some pages are cut mid-tag, leaving e.g. 'class="job-desc mb">' at the start
    t = re.sub(r'^[^<>]{0,80}?"\s*/?>\s*', "", t) if re.match(r'^[^<>]{0,80}?(?:class|id|style)=', t) else t
    if len(t) <= n:
        return t
    cut = t[:n]
    sp = cut.rfind(" ")
    if sp > n * 0.6:
        cut = cut[:sp]
    return cut.rstrip(" ,.;:-") + "…"


def between(s, start, end=None):
    """Return the part of s from the first `start` marker to the next `end` marker."""
    i = s.find(start)
    if i < 0:
        return None
    if end:
        j = s.find(end, i + len(start))
        if j > i:
            return s[i:j]
    return s[i:]


def main_html(page):
    for start, end in (("<main", "</main>"), ("<article", "</article>")):
        part = between(page, start, end)
        if part and len(part) > 500:
            return part
    return page


def jsonld_jobposting(page):
    for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        raw = m.group(1).strip()
        try:
            d = json.loads(raw)
        except ValueError:
            try:
                d = json.loads(html.unescape(raw))
            except ValueError:
                continue
        items = d if isinstance(d, list) else (d.get("@graph") if isinstance(d, dict) and "@graph" in d else [d])
        for it in items or []:
            if isinstance(it, dict) and "JobPosting" in str(it.get("@type")):
                return it
    return None


def meta_content(page, prop):
    m = re.search(r'<meta[^>]+(?:property|name)="%s"[^>]+content="([^"]*)"' % re.escape(prop), page)
    return html.unescape(m.group(1)) if m else None


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

MONTHS = {}
for _i, _names in enumerate([
        "jan january januari januar tammikuu", "feb february februari februar helmikuu",
        "mar march mars marts maaliskuu", "apr april huhtikuu",
        "may maj mai toukokuu", "jun june juni kesäkuu",
        "jul july juli heinäkuu", "aug august augusti elokuu",
        "sep sept september syyskuu", "oct okt october oktober lokakuu",
        "nov november marraskuu", "dec des december desember joulukuu"], start=1):
    for _n in _names.split():
        MONTHS[_n] = _i


def _mkdate(y, m, d):
    try:
        y, m, d = int(y), int(m), int(d)
        if 2000 <= y <= 2100:
            return dt.date(y, m, d)
    except (ValueError, TypeError):
        pass
    return None


def parse_date(s):
    """Best-effort date parser -> 'YYYY-MM-DD' or None (day-first for numeric dates)."""
    if s is None or s == "":
        return None
    if isinstance(s, (int, float)):
        try:
            secs = s / 1000.0 if s > 1e11 else float(s)
            return dt.datetime.fromtimestamp(secs).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    s = str(s).strip()
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        d = _mkdate(m.group(1), m.group(2), m.group(3))
        if d:
            return d.isoformat()
    m = re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b", s)
    if m:
        d = _mkdate(m.group(3), m.group(2), m.group(1))
        if d:
            return d.isoformat()
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?[ .\-]*(?:of )?([A-Za-zäÄ]{3,10})\.?[ .,\-]*(\d{4})\b", s)
    if m and m.group(2).lower() in MONTHS:
        d = _mkdate(m.group(3), MONTHS[m.group(2).lower()], m.group(1))
        if d:
            return d.isoformat()
    m = re.search(r"\b([A-Za-z]{3,10})\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})\b", s)
    if m and m.group(1).lower() in MONTHS:
        d = _mkdate(m.group(3), MONTHS[m.group(1).lower()], m.group(2))
        if d:
            return d.isoformat()
    try:
        return email.utils.parsedate_to_datetime(s).date().isoformat()
    except (TypeError, ValueError, IndexError):
        return None


def parse_relative_posted(s):
    """Workday 'Posted Today' / 'Posted Yesterday' / 'Posted 3 Days Ago'."""
    s = (s or "").lower()
    if "today" in s:
        return TODAY.isoformat()
    if "yesterday" in s:
        return (TODAY - dt.timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\+? days? ago", s)
    if m and "+" not in s:
        return (TODAY - dt.timedelta(days=int(m.group(1)))).isoformat()
    return None


DEADLINE_KW = re.compile(
    r"(?i)(application deadline|deadline for (?:the )?applications?|deadline|closing date(?: for applications)?|"
    r"apply (?:no later than|by|before)|application period ends|applications? (?:must|should) be "
    r"(?:submitted|received) (?:by|no later than|before)|last application date|last day to apply|"
    r"sista ansökningsdag|sista dag för ansökan|ansök senast|søknadsfrist|ansøgningsfrist|"
    r"hakuaika päättyy|viimeinen hakupäivä|umsóknarfrestur(?: er til og með)?|application period)")


def deadline_from_text(text):
    if not text:
        return None
    lo, hi = TODAY - dt.timedelta(days=400), TODAY + dt.timedelta(days=500)
    for m in DEADLINE_KW.finditer(text[:30000]):
        window = text[m.end():m.end() + 110]
        d = parse_date(window)
        if d and lo <= dt.date.fromisoformat(d) <= hi:
            return d
    return None


# ---------------------------------------------------------------------------
# Doctoral-position filter
# ---------------------------------------------------------------------------

PHD_ANY = re.compile(
    r"(?ix) \bph\.?\s?d\b | \bphd | (?<!post-)(?<!post\s)(?<!pre-)\bdoctoral\b | (?<!post)doktorand | (?<!postdoktor)stipendiat"
    r" | v[äa]it[öo]skirjatutkija | \bearly[-\s]stage\s+researcher | \bdoktorsnem | \bdoctorate\b | erhvervsph")
PHD_ROLE = re.compile(
    r"(?ix) ph\.?\s?d[\s.-]*(?:student|candidate|position|fellow|scholarship|stipend|project|studentship|"
    r"researcher|programme|program|research\s+fellow|opportunit|place|vacanc|stilling|studerende|"
    r"or\s+post|and/or\s+post|/\s*post)"
    r" | doctoral\s+(?:student|candidate|researcher|position|fellow|scholarship|programme|program|network|research)"
    r" | (?<!post)doktorand | (?<!postdoktor)stipendiat | v[äa]it[öo]skirjatutkija | early[-\s]stage | doktorsnem | erhvervsph")
NOT_PHD = re.compile(
    r"(?i)post-?doc|postdoktor|tutkijatohtori|\bprofess|lecturer|\blektor|adjunkt|tenure|"
    r"research engineer|forskningsingenjör|\bforsker\b|\bforskare\b|\bscientist\b|"
    r"researcher with|\bwith (?:a )?ph\.?d|ph\.?d\.? (?:degree|holder|required)|\bkandidat\b")
NORWAY_FELLOW = re.compile(r"(?i)(?<!postdoctoral )(?<!post-doctoral )\bresearch fellow")
GENERIC_RESEARCHER = re.compile(r"(?i)junior researcher|project researcher|nuorempi tutkija|projektitutkija")
TEXT_SAYS_PHD = re.compile(r"(?i)doctoral (?:studies|degree|student|programme|program|researcher)|\bph\.?d\b|väitöskirja")


def is_phd(title, hint=None, norway=False, text=""):
    if hint is True:
        return True
    t = title or ""
    strong = bool(PHD_ANY.search(t))
    if not strong and norway and NORWAY_FELLOW.search(t) and not re.search(r"(?i)post-?doc", t):
        return True
    if strong:
        if NOT_PHD.search(t) and not PHD_ROLE.search(t):
            return False
        return True
    if GENERIC_RESEARCHER.search(t) and text and TEXT_SAYS_PHD.search(text[:5000]):
        return True
    return False


# ---------------------------------------------------------------------------
# Relevance keywords (English plus the common Nordic-language forms)
# ---------------------------------------------------------------------------

def _rx(p):
    return re.compile(p, re.I)


CORE_TERMS = [
    ("multispectral", _rx(r"\bmulti-?spe[ck]tr|\bmonispektri")),
    ("hyperspectral", _rx(r"\bhyper-?spe[ck]tr|\bhyperspektri")),
    ("spectral imaging", _rx(r"\bspectral(?:ly)?[- ]resolved imag|\bspectral imag|\bspektral ?avbild|\bspektrale? (?:avbildning|billed)|\bspektrikuva")),
    ("imaging spectroscopy", _rx(r"\bimaging spectro|\bavbildande spektroskopi|\bspectral imager")),
    ("spectral camera", _rx(r"\bspectral (?:camera|sensor)s?\b|\bspe[ck]tral ?kamera|\bspektrikamera")),
    ("snapshot spectral", _rx(r"\bsnapshot (?:hyper|multi)?spectral")),
    ("spectral filter", _rx(r"\bspectral filter|\bspektralfilter")),
    ("Fabry-Perot", _rx(r"\bfabry[- –]?p[eé]rot")),
    ("metasurface", _rx(r"\bmeta-?surfaces?\b|\bmetaytor|\bmetapin")),
    ("metalens", _rx(r"\bmeta-?lens")),
    ("meta-optics", _rx(r"\bmeta-?optic")),
    ("colour imaging", _rx(r"\bcolou?r imag|\bcolou?r science|\bcolou?r reproduction|\bcolorimetr|\bcolourimetr")),
    ("image sensor", _rx(r"\bimage sensors?\b|\bimaging sensors?\b|\bbildsensor|\bkuvasensor|\bcmos imag")),
    ("spectropolarimetric", _rx(r"\bspectro-?polarimetr")),
]
REMOTE_SENSING = _rx(r"\bremote[- ]sensing|\bfjärranalys|\bkaukokartoit|\bfjernmåling|\bfjernanalys|\bearth observation")
IMAGING_MENTION = _rx(r"\bimag(?:e|es|ing|ery)\b|\bcamera|\bkamera|\bavbildning|\bsatellite data|\bkuvantam|\bkuva-aineist|\bbilder\b|\bbilde\b|\bdrone|\buav\b|\blidar")
# (label, regex, minimum mentions in the description when the term is not in the title).
# Broad words such as "microscopy" or "photonics" turn up in department boilerplate and in
# biology/chemistry ads that merely use a microscope, so they need repeated mentions.
ADJ_TERMS = [
    ("nanophotonics", _rx(r"\bnano-?photonic|\bnanofotonik|\bnanofotoniikka"), 1),
    ("computational imaging", _rx(r"\bcomputational (?:imaging|photography|optics)"), 1),
    ("computer vision", _rx(r"\bcomputer vision|\bmachine vision|\bvision[- ]language|\bdatorseende|\bkonenäkö|\bdatasyn\b|\bmaskinsyn"), 2),
    ("image analysis", _rx(r"\bimage analys|\bimage processing|\bbildanalys|\bbildbehandling|\bkuva-analyysi|\bkuvankäsittely|\bbildeanalyse|\bbilledanalyse"), 2),
    ("photonics", _rx(r"\bphotonics?\b|\bfotonik|\bfotoniikka"), 3),
    ("optics", _rx(r"\boptics\b|\boptik\b|\boptikk\b|\boptiikka|\blaser spectroscop|\boptical (?:spectroscop|imaging|sensing|metrology|coherence)"), 3),
    ("light field", _rx(r"\blight[- ]field"), 1),
    ("polarimetric", _rx(r"\bpolarimetr|\bpolari[sz]ation imaging"), 1),
    ("plant phenotyping", _rx(r"\bplant phenotyp|\b(?:crop|field|high-throughput|image-based) phenotyp|\bväxtfenotyp|\bplantefenotyp"), 1),
    ("precision agriculture", _rx(r"\bprecision (?:agricult|farming)|\bprecisionsodling|\bpresisjonslandbruk|\bprecisionsjordbrug"), 1),
    ("earth observation", _rx(r"\bearth observation|\bjordobservation|\bjordobservasjon"), 1),
    ("microscopy", _rx(r"\bmicroscop|\bmikroskop"), 5),
]
# Telecom-style optics/photonics wording that should not count on its own.
TELECOM_NOISE = _rx(r"\bfib(?:er|re)[- ]optics?\b|\boptical (?:fib(?:er|re)|communication|network|transceiver)s?\b")


def classify(title, text):
    title = TELECOM_NOISE.sub(" ", title or "")
    body = TELECOM_NOISE.sub(" ", text or "")
    blob = title + "\n" + body
    core = [lab for lab, rx in CORE_TERMS if rx.search(blob)]
    adj = [lab for lab, rx, need in ADJ_TERMS if rx.search(title) or len(rx.findall(body)) >= need]
    # remote sensing on its own is adjacent (ecology and climate ads use it loosely);
    # it reaches "core" only together with a core term such as multispectral or hyperspectral
    if REMOTE_SENSING.search(blob):
        adj.append("remote sensing")
    if core:
        return "core", core + [a for a in adj if a not in core]
    if adj:
        return "adjacent", adj
    return None, []


# Extra topics beside spectral imaging (added 2026-11-30): responsible AI, dementia and
# Alzheimer's, and ageing and care of older adults. Same (label, regex, minimum mentions
# when not in the title) scheme as ADJ_TERMS. Bare "ageing"/"aging" is left out on purpose:
# battery, material and polymer ageing ads use it all the time.
TOPIC_TERMS = {
    "rai": [
        ("responsible AI", _rx(r"\bresponsible (?:ai|artificial intelligence|machine learning|computing|data science)\b|\bansvarsfull (?:ai|artificiell)|\bansvarlig (?:ki|kunstig|ai)\b|\bvastuullis\w* tekoäl"), 1),
        ("trustworthy AI", _rx(r"\btrustworthy (?:ai|artificial intelligence|machine learning|ml|autonomous)|\btillförlitlig (?:ai|artificiell)|\bluotettav\w* tekoäl|\bpålitelig (?:ki|kunstig)"), 1),
        ("AI ethics", _rx(r"\b(?:ai|machine|algorithmic) ethics\b|\bethics (?:of|in) (?:ai|artificial intelligence|algorithms|technology|data|machine learning)\b|\bethical (?:ai|artificial intelligence|machine learning)\b|\bai[- ]etik|\btekoälyn etiik|\bteknologietikk|\bteknikens etik"), 1),
        ("explainable AI", _rx(r"\bexplainable (?:ai|artificial intelligence|machine learning|ml|deep learning|models?|predictions?|methods?)\b|\bexplainability\b|\bxai\b|\binterpretab(?:le|ility) (?:of )?(?:ai|machine learning|ml|deep learning|neural)|\bförklarbar (?:ai|artificiell|maskininlärning)|\bselitettäv\w* tekoäl"), 2),
        ("algorithmic fairness", _rx(r"\b(?:algorithmic|ai|ml|model) fairness\b|\bfairness (?:in|of) (?:ai|machine learning|ml|algorithm)|\bfair (?:machine learning|ai)\b|\b(?:algorithmic|ai) bias\b|\bbias(?:es)? in (?:ai|machine learning|algorithm)"), 1),
        ("AI governance", _rx(r"\bai governance\b|\bthe (?:eu )?ai act\b|\bai regulation|\bai policy\b|\b(?:regulat\w*|governance|accountability|oversight|auditing) (?:\w+ ){0,3}(?:of|for) (?:ai|artificial intelligence|algorithms|algorithmic systems)\b"), 1),
        ("privacy-preserving AI", _rx(r"\bprivacy[- ]preserving (?:ai|machine learning|ml|learning|data analys\w*|analytics|federated|health data|deep learning)|\bdifferential privacy\b|\bprivacy (?:in|of) (?:ai|machine learning|llms?|large language models)"), 1),
        ("federated learning", _rx(r"\bfederated learning\b"), 2),
        ("human-centred AI", _rx(r"\bhuman[- ]cent(?:er|re)d (?:ai|artificial intelligence|machine learning)|\bhuman[- ]ai (?:interaction|collaboration|teaming)|\bsocietal (?:impacts?|implications|aspects|consequences) of (?:ai|artificial intelligence)"), 1),
        ("AI and society", _rx(r"\bai (?:and|&|in) society\b"), 2),
    ],
    "dementia": [
        ("dementia", _rx(r"\bdementi|\bdemens|\bmuistisairau|\bmuistisairas"), 2),
        ("Alzheimer's", _rx(r"\balzheimer"), 2),
        ("cognitive decline", _rx(r"\bcognitive (?:decline|impairment|ageing|aging|frailty)|\bmild cognitive|\bkognitiv (?:svikt|svekkelse|svækkelse|nedsättning)|\bkognitiivi\w* heikkene"), 2),
        ("neurodegeneration", _rx(r"\bneurodegenerat|\bnevrodegenerat|\bneurodegenerativ"), 2),
    ],
    "ageing": [
        ("older adults", _rx(r"\bolder (?:adults?|people|persons?|individuals|patients|population|women|men|workers|drivers|citizens)\b|\belderly\b|\bseniors\b|\bäldre (?:personer|människor|vuxna|patienter)|\beldre (?:personer|mennesker|voksne|pasienter)|\bældre (?:mennesker|personer|borgere)|\bikääntyne|\bikäihmi|\bvanhu(?:s|ks)"), 2),
        ("ageing research", _rx(r"\bhealthy (?:ageing|aging)|\bactive (?:ageing|aging)|\b(?:ageing|aging) (?:population|society|societies|people|persons|adults|and health|well|in place|research|workforce)\b|\bpopulation (?:ageing|aging)|\bgerontolog|\bgeriatri|\bgerontechnolog|\bäldreforskning|\baldringsforskning|\baldring\b|\bikääntymi"), 1),
        ("elderly care", _rx(r"\b(?:elderly|elder|aged|geriatric|dementia|long[- ]term|residential|nursing[- ]home) care\b|\beldercare|\bnursing homes?\b|\bcare homes?\b|\bhome[- ]care\b|\bäldreomsorg|\beldreomsorg|\bældrepleje|\bhemtjänst|\bhjemmetjeneste|\bhjemmesykepleie|\bsykehjem|\bplejehjem|\bvanhustyö|\bvanhuspalvel|\bkotihoi|\bhoivakoti|\bomsorgsforskning|\bcare research\b"), 1),
        ("health and care services", _rx(r"\bhelse- og omsorgstjenest|\bomsorgstjenest|\bkommunale helse- og omsorg|\bsocial care\b|\b(?:health|social) and (?:social )?care services\b|\bcare services for older"), 2),
        ("welfare / assistive technology", _rx(r"\bwelfare technolog|\bvelferdsteknologi|\bvälfärdsteknik|\bvelfærdsteknologi|\bhyvinvointiteknologi|\bassistive (?:technolog|robot|device|living)|\bambient assisted living|\b(?:ageing|aging) in place\b|\bfrailty\b|\bfall (?:detection|prevention|risk)"), 2),
    ],
}
TOPIC_LABELS = {"spectral": "Spectral imaging", "rai": "Responsible AI",
                "dementia": "Dementia & Alzheimer's", "ageing": "Ageing & care"}


def classify_topics(title, text):
    """{topic: [matched labels]} for the extra topics; empty dict when none match."""
    title = title or ""
    body = text or ""
    out = {}
    for topic, terms in TOPIC_TERMS.items():
        hit = [lab for lab, rx, need in terms if rx.search(title) or len(rx.findall(body)) >= need]
        if hit:
            out[topic] = hit
    return out


REF_RX = re.compile(r"(?i)(?:reference (?:number|no)\.?|ref\.? ?no\.?|diarienummer|dnr\.?|referensnummer|"
                    r"ärendenummer|case (?:number|no)\.?|saksnummer|journal ?n(?:o|r)\.?)[\s:]*"
                    r"((?:[A-Z]{2,6}[ -]?)?20\d\d[/-]\d{2,6})")
ENGLISH_WORDS = re.compile(r"(?i)\b(?:phd|doctoral|student|position|in|and|of|the|with|for|on)\b")


def ref_number(text):
    m = REF_RX.search(text or "")
    return re.sub(r"\s+", "", m.group(1).upper()) if m else None


# ---------------------------------------------------------------------------
# Source definitions
# ---------------------------------------------------------------------------

class Source:
    def __init__(self, name, url, run, uni_id=None, expect_min=1, window=False, norway=False):
        self.name = name
        self.url = url
        self.run = run
        self.uni_id = uni_id
        self.expect_min = expect_min
        self.window = window          # listing shows only the newest N jobs
        self.norway = norway
        self.warning = None


def posting(src, pid, title, url, uni_id=None, org=None, deadline=None, posted=None, text="",
            hint=None, detail=None, full_text=False):
    uni_id = uni_id or src.uni_id or uni_from_org(org)
    uname, country = UNIS.get(uni_id, (None, None))
    return {
        "id": pid, "title": one_line(html.unescape(title or "")), "url": url,
        "uni_id": uni_id, "org": org or uname or "", "country": country,
        "deadline": parse_date(deadline) if deadline else None,
        "posted": parse_date(posted) if posted else None,
        "text": text or "", "hint": hint, "detail": detail, "full_text": full_text,
        "source": src.name,
    }


def detail_from_page(url, start=None, end=None):
    """Generic detail fetcher: JSON-LD JobPosting, else a page slice, else <main>."""
    def run():
        page = fetch(url)
        jp = jsonld_jobposting(page)
        out = {"text": "", "deadline": None, "posted": None}
        if jp:
            out["text"] = html_to_text(html.unescape(str(jp.get("description") or "")))
            out["deadline"] = parse_date(jp.get("validThrough"))
            out["posted"] = parse_date(jp.get("datePosted"))
        if len(out["text"]) < 200:
            part = between(page, start, end) if start else None
            out["text"] = html_to_text(part or main_html(page))
        if not out["deadline"]:
            out["deadline"] = deadline_from_text(out["text"])
        return out
    return run


# --- Varbi (RSS gives every job + description, /en/ list gives English titles and deadlines)

def varbi(tenant, uni_id):
    base = "https://%s.varbi.com" % tenant

    def run(src):
        items, errs = {}, []
        try:
            root = ET.fromstring(fetch(base + "/what:rssfeed/"))
            for it in root.iter("item"):
                m = re.search(r"jobID:(\d+)", it.findtext("link") or "")
                if m:
                    items[m.group(1)] = {"title": it.findtext("title") or "",
                                         "text": html_to_text(it.findtext("description") or ""),
                                         "posted": it.findtext("pubDate")}
        except (FetchError, ET.ParseError) as e:
            errs.append("RSS: %s" % e)
        try:
            page = fetch(base + "/en/")
            for row in re.findall(r"<tr>(.*?)</tr>", page, re.S):
                m = re.search(r'pos-title">\s*<a href="[^"]*jobID:(\d+)[^"]*">(.*?)</a>', row, re.S)
                if not m:
                    continue
                d = items.setdefault(m.group(1), {"title": "", "text": "", "posted": None})
                d["title"] = html_to_text(m.group(2)) or d["title"]
                e_ = re.search(r'pos-ends">.*?>\s*([^<]+?)\s*<', row, re.S)
                d["deadline"] = e_.group(1) if e_ else None
                s_ = re.search(r'pos-subcompany">\s*([^<]+?)\s*<', row, re.S)
                d["org"] = s_.group(1) if s_ else None
        except FetchError as e:
            errs.append("list page: %s" % e)
        if len(errs) == 2:
            raise FetchError("; ".join(errs))
        if errs:
            src.warning = "; ".join(errs)
        out = []
        for jid, d in items.items():
            url = "%s/en/what:job/jobID:%s/" % (base, jid)
            out.append(posting(src, "varbi-%s-%s" % (tenant, jid), d["title"], url,
                               deadline=d.get("deadline"), posted=d.get("posted"), text=d["text"],
                               detail=varbi_detail(url)))
        return out
    return Source("Varbi %s" % tenant, base + "/en/", run, uni_id=uni_id, expect_min=5)


def varbi_detail(url):
    def run():
        page = fetch(url)
        part = between(page, 'class="job-desc', 'class="subcompany-footer') or between(page, 'class="job-desc', 'class="company-footer')
        text = html_to_text(part or main_html(page))
        pub = re.search(r'quick-info-published">\s*<th>[^<]*</th>\s*<td>\s*([^<]+)', page)
        end = re.search(r'quick-info-ends">\s*<th>[^<]*</th>\s*<td>\s*([^<]+)', page)
        return {"text": text, "posted": parse_date(pub.group(1)) if pub else None,
                "deadline": parse_date(end.group(1)) if end else None}
    return run


# --- ReachMee (Chalmers, LiU, GU, LTU, SLU): server-rendered job table per site/language

def reachmee(key, inst, cust, sites, uni_id):
    base = "https://web103.reachmee.com/ext/%s/%s" % (inst, cust)

    def run(src):
        jobs, errs = {}, []
        for site, validator, lang in sites:
            try:
                page = fetch("%s/main?site=%s&validator=%s&lang=%s" % (base, site, validator, lang))
            except FetchError as e:
                errs.append("site %s: %s" % (site, e))
                continue
            for row in re.findall(r"<tr>(.*?)</tr>", page, re.S):
                m = re.search(r"href='([^']*job_id=(\d+)[^']*)'[^>]*>(.*?)</a>", row, re.S)
                if not m:
                    continue
                jid = m.group(2)
                dl = re.search(r'data-order="\d+"[^>]*>(\d{4}-\d{2}-\d{2})<', row)
                d = jobs.setdefault(jid, {})
                if lang == "UK" or not d.get("title"):
                    d["title"] = html_to_text(m.group(3))
                    d["url"] = html.unescape(m.group(1))
                if dl:
                    d["deadline"] = dl.group(1)
        if errs and not jobs:
            raise FetchError("; ".join(errs))
        if errs:
            src.warning = "; ".join(errs)
        return [posting(src, "reachmee-%s-%s" % (key, jid), d["title"], d["url"], deadline=d.get("deadline"),
                        detail=detail_from_page(d["url"]))
                for jid, d in jobs.items()]
    s0 = sites[0]
    return Source("ReachMee %s" % key, "%s/main?site=%s&validator=%s&lang=%s" % (base, s0[0], s0[1], s0[2]),
                  run, uni_id=uni_id, expect_min=5)


# --- Jobbnorge (all Norwegian universities on Jobbnorge): public search API + job API

def jobbnorge():
    q = "&".join("employer=%d" % e for e in JOBBNORGE_EMPLOYERS) + "&language=2"
    url = "https://publicapi.jobbnorge.no/v3/jobs?" + q

    def run(src):
        d = fetch_json(url)
        out = []
        for j in d.get("jobs", []):
            jt = j.get("jobType") or {}
            hint = True if "stipendiat" in (jt.get("name") or "").lower() else None
            uid = JOBBNORGE_EMPLOYERS.get(j.get("employerID")) or uni_from_org(j.get("employer"))
            out.append(posting(src, "jobbnorge-%s" % j["id"], j.get("title"),
                               "https://www.jobbnorge.no/en/available-jobs/job/%s" % j["id"],
                               uni_id=uid, org=j.get("employer"), deadline=j.get("deadline"),
                               posted=j.get("publicationDate"), text=j.get("summary") or "",
                               hint=hint, detail=jobbnorge_detail(j["id"])))
        return out
    return Source("Jobbnorge (NTNU, UiO, UiB, UiT, NMBU, USN, UiA, UiS, OsloMet, HVL, VID, Nord)", url, run, expect_min=40, norway=True)


def jobbnorge_detail(jid):
    def run():
        d = None
        for lang in (2, 1):
            try:
                d = fetch_json("https://id.jobbnorge.no/api/joblisting?jobId=%s&languageId=%d" % (jid, lang))
            except FetchError:
                d = None
            if d and d.get("components"):
                break
        if not d:
            raise FetchError("no job listing data")
        parts = []
        for c in d.get("components") or []:
            for k in ("heading", "text", "column1", "column2"):
                if c.get(k):
                    parts.append(html_to_text(str(c[k])))
            for li in c.get("listItems") or c.get("items") or []:
                if isinstance(li, dict):
                    parts.extend(html_to_text(str(v)) for v in li.values() if isinstance(v, str))
        return {"text": "\n".join(p for p in parts if p), "deadline": None, "posted": None}
    return run


# --- Laura / rekrytointi.com (Tampere, Åbo Akademi): RSS per job group with full description

def laura(sub, jgids, uni_id):
    base = "https://%s.rekrytointi.com/paikat/" % sub
    ns = "{https://%s.rekrytointi.com/#}" % sub

    def run(src):
        jobs, errs = {}, []
        for g in jgids:
            try:
                root = ET.fromstring(fetch("%s?o=A_RSS&jgid=%d" % (base, g)))
            except (FetchError, ET.ParseError) as e:
                errs.append("jgid %d: %s" % (g, e))
                continue
            for it in root.iter("item"):
                jid = it.findtext(ns + "jobid") or (re.search(r"jid=(\d+)", it.findtext("link") or "") or [None, None])[1]
                if not jid or jid in jobs:
                    continue
                jobs[jid] = posting(src, "laura-%s-%s" % (sub, jid), it.findtext("title"), it.findtext("link"),
                                    org=it.findtext(ns + "department"),
                                    deadline=it.findtext(ns + "enddate"), posted=it.findtext(ns + "startdate"),
                                    text=html_to_text(it.findtext(ns + "description") or ""), full_text=True)
        if errs and not jobs:
            raise FetchError("; ".join(errs))
        if errs:
            src.warning = "; ".join(errs)
        return list(jobs.values())
    return Source("Laura %s" % sub, "%s?o=A_RSS&jgid=%d" % (base, jgids[0]), run, uni_id=uni_id,
                  expect_min=1 if sub == "abo" else 3)


# --- TalentAdore JSON career feeds (Turku, LUT)

def talentadore_feed(key, feed_id, params_list, uni_id, expect_min=1):
    def run(src):
        jobs, errs = {}, []
        for p in params_list:
            u = "https://ats.talentadore.com/positions/%s/json?v=2&%s&tags=&notTags=&businessUnits=&notBusinessUnits=&display_description=job_ad&categories=tags_and_extras" % (feed_id, p)
            try:
                d = fetch_json(u)
            except FetchError as e:
                errs.append(str(e))
                continue
            for j in d.get("jobs") or []:
                tok = j.get("job_token") or j.get("id")
                if not tok or tok in jobs:
                    continue
                jobs[tok] = posting(src, "ta-%s-%s" % (key, tok), j.get("name"), j.get("link"),
                                    org=j.get("business_unit_name"), deadline=j.get("due_date"),
                                    posted=j.get("start_date"),
                                    text=j.get("description_text") or html_to_text(j.get("description_html") or ""),
                                    full_text=True)
        if errs and not jobs:
            raise FetchError("; ".join(errs))
        if errs:
            src.warning = "; ".join(errs)
        return list(jobs.values())
    return Source("TalentAdore %s" % key, "https://ats.talentadore.com/positions/%s/json" % feed_id, run,
                  uni_id=uni_id, expect_min=expect_min)


def ta_token(url):
    m = re.search(r"/apply/[^/]+/([A-Za-z0-9]+)", url or "")
    return m.group(1) if m else None


# --- University of Jyväskylä: Drupal list of TalentAdore postings (en + fi, paginated)

def jyu():
    lists = ["https://www.jyu.fi/en/about-us/work-with-us/current-vacancies-at-the-university-of-jyvaskyla",
             "https://www.jyu.fi/fi/meista/tule-meille-toihin/avoimet-tyopaikat"]

    def run(src):
        jobs, errs = {}, []
        for base in lists:
            for pg in range(6):
                try:
                    page = fetch("%s?page=%d" % (base, pg))
                except FetchError as e:
                    errs.append(str(e))
                    break
                arts = page.split("<article ")[1:]
                for a in arts:
                    m = re.search(r'href="(https://ats\.talentadore\.com/apply/[^"]+)"[^>]*>\s*<span class="link__text">\s*(.*?)\s*</span>', a, re.S)
                    if not m:
                        continue
                    tok = ta_token(m.group(1))
                    if not tok or tok in jobs:
                        continue
                    txt = one_line(html_to_text(a))
                    posted = re.search(r"Posted on\s+(\d{1,2}\.\d{1,2}\.\d{4})|Julkaistu\s+(\d{1,2}\.\d{1,2}\.\d{4})", txt)
                    dl = re.search(r"(?:Application deadline|Hakuaika päättyy|Haku päättyy)\s+(\d{1,2}\.\d{1,2}\.\d{4})", txt)
                    unit = re.search(r'field-position-author[^>]*>\s*([^<]+?)\s*<', a)
                    jobs[tok] = posting(src, "ta-jyu-%s" % tok, html_to_text(m.group(2)), m.group(1),
                                        org=unit.group(1) if unit else None,
                                        deadline=dl.group(1) if dl else None,
                                        posted=(posted.group(1) or posted.group(2)) if posted else None,
                                        detail=detail_from_page(m.group(1)))
                if 'rel="next"' not in page:
                    break
        if errs and not jobs:
            raise FetchError("; ".join(errs))
        if errs:
            src.warning = "; ".join(errs)
        return list(jobs.values())
    return Source("JYU vacancies (TalentAdore)", lists[0], run, uni_id="university-of-jyvaskyla", expect_min=3)


# --- VTT: careers page table of TalentAdore links

def vtt():
    url = "https://www.vttresearch.com/en/careers/come-and-build-future-vtt"

    def run(src):
        page = fetch(url)
        out = []
        for row in re.findall(r"<tr>(.*?)</tr>", page, re.S):
            m = re.search(r'href="(https://ats\.talentadore\.com/apply/[^"]+)"', row)
            t = re.search(r'views-field-title">\s*(.*?)\s*</td>', row, re.S)
            if not m or not t:
                continue
            tok = ta_token(m.group(1))
            dl = re.search(r'datetime="([^"]+)"', row)
            out.append(posting(src, "ta-vtt-%s" % tok, html_to_text(t.group(1)), m.group(1),
                               deadline=dl.group(1) if dl else None, detail=detail_from_page(m.group(1))))
        return out
    return Source("VTT careers (TalentAdore)", url, run, uni_id="vtt", expect_min=3)


# --- Aalto: Workday cxs JSON (aalto.fi itself refuses scripted clients)

def workday_aalto():
    base = "https://aalto.wd3.myworkdayjobs.com"
    api = base + "/wday/cxs/aalto/aalto"

    def run(src):
        out, offset, total = [], 0, None
        while True:
            d = fetch_json(api + "/jobs", data=json.dumps({"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": ""}),
                           headers={"Content-Type": "application/json"})
            if total is None:
                total = d.get("total") or 0
            jp = d.get("jobPostings") or []
            for j in jp:
                path = j.get("externalPath") or ""
                rid = (j.get("bulletFields") or [path.rsplit("_", 1)[-1]])[0]
                out.append(posting(src, "wd-aalto-%s" % rid, j.get("title"), base + "/en-US/aalto" + path,
                                   posted=parse_relative_posted(j.get("postedOn")), detail=workday_detail(api + path)))
            offset += len(jp)
            if not jp or offset >= total or offset > 400:
                break
        return out
    return Source("Workday Aalto", base + "/aalto", run, uni_id="aalto-university", expect_min=5)


def workday_detail(url):
    def run():
        d = fetch_json(url).get("jobPostingInfo") or {}
        return {"text": html_to_text(d.get("jobDescription") or ""), "posted": parse_date(d.get("startDate")),
                "deadline": parse_date(d.get("endDate")) or deadline_from_text(html_to_text(d.get("jobDescription") or ""))}
    return run


# --- Oracle Recruiting Cloud (DTU, SDU)

def oracle(key, host, site, uni_id):
    rest = "https://%s/hcmRestApi/resources/latest" % host

    def run(src):
        out, offset = [], 0
        while True:
            u = ("%s/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
                 "&finder=findReqs;siteNumber=%s,facetsList=CATEGORIES,limit=100,offset=%d,sortBy=POSTING_DATES_DESC"
                 % (rest, site, offset))
            d = fetch_json(u)
            item = (d.get("items") or [{}])[0]
            reqs = item.get("requisitionList") or []
            total = item.get("TotalJobsCount") or 0
            for r in reqs:
                jid = r.get("Id")
                out.append(posting(src, "orc-%s-%s" % (key, jid), r.get("Title"),
                                   "https://%s/hcmUI/CandidateExperience/en/sites/%s/job/%s" % (host, site, jid),
                                   posted=r.get("PostedDate"), deadline=r.get("PostingEndDate"),
                                   text=r.get("ShortDescriptionStr") or "", detail=oracle_detail(rest, site, jid)))
            offset += len(reqs)
            if not reqs or offset >= total or offset > 600:
                break
        return out
    return Source("Oracle %s" % key, "https://%s/hcmUI/CandidateExperience/en/sites/%s/requisitions" % (host, site),
                  run, uni_id=uni_id, expect_min=10)


def oracle_detail(rest, site, jid):
    def run():
        u = ('%s/recruitingCEJobRequisitionDetails?expand=all&onlyData=true&finder=ById;Id=%%22%s%%22,siteNumber=%s'
             % (rest, jid, site))
        x = (fetch_json(u).get("items") or [{}])[0]
        txt = "\n".join(html_to_text(x.get(k) or "") for k in
                        ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr", "CorporateDescriptionStr"))
        return {"text": txt.strip(), "posted": parse_date(x.get("ExternalPostedStartDate")),
                "deadline": parse_date(x.get("ExternalPostedEndDate")) or deadline_from_text(txt)}
    return run


# --- University of Helsinki: SuccessFactors career site search (the RSS feed is capped at 20)

def helsinki():
    base = "https://jobs.helsinki.fi"

    def run(src):
        jobs, start = {}, 0
        while start < 500:
            page = fetch("%s/search/?q=&locale=en_US&sortColumn=referencedate&sortDirection=desc&startrow=%d" % (base, start))
            rows = re.findall(r'<tr class="data-row">(.*?)</tr>', page, re.S)
            for row in rows:
                m = re.search(r'href="(/job/[^"]+/(\d+)/)"[^>]*>(.*?)</a>', row, re.S)
                if not m or m.group(2) in jobs:
                    continue
                dt_ = re.search(r'class="jobDate">\s*([^<]+?)\s*<', row)
                url = base + m.group(1)
                jobs[m.group(2)] = posting(src, "uh-%s" % m.group(2), html_to_text(m.group(3)), url,
                                           posted=dt_.group(1) if dt_ else None,
                                           detail=detail_from_page(url, 'class="jobdescription"', 'class="job-location"'))
            tot = re.search(r"Results <b>[^<]*</b> of <b>(\d+)</b>", page)
            start += max(len(rows), 1)
            if not rows or not tot or start >= int(tot.group(1)):
                break
        return list(jobs.values())
    return Source("SuccessFactors Helsinki", base + "/search/?q=&locale=en_US", run,
                  uni_id="university-of-helsinki", expect_min=5)


# --- University of Copenhagen: all-vacancies table

def ku():
    url = "https://employment.ku.dk/all-vacancies/"

    def run(src):
        page = fetch(url)
        out = []
        for row in re.findall(r'<tr class="vacancy-specs">(.*?)</tr>', page, re.S):
            cells = re.findall(r"<td>(.*?)</td>", row, re.S)
            m = re.search(r'href="([^"]*\?show=(\d+))">(.*?)</a>', row, re.S)
            if not m:
                continue
            link = urllib.parse.urljoin(url, html.unescape(m.group(1)))
            org = html_to_text(cells[2]) if len(cells) > 2 else None
            out.append(posting(src, "ku-%s" % m.group(2), html_to_text(m.group(3)), link,
                               org=None, deadline=html_to_text(cells[3]) if len(cells) > 3 else None,
                               text=org or "",
                               detail=detail_from_page(link, 'class="vacancy_details_area"', 'class="pxs_signature"')))
        return out
    return Source("KU all vacancies", url, run, uni_id="university-of-copenhagen", expect_min=10)


# --- Aarhus University: Emply data embedded in the vacancy page

def aarhus():
    url = "https://www.au.dk/om/stillinger"

    def run(src):
        page = fetch(url)
        out, seen = [], set()
        for m in re.finditer(r"DYCON\.EmplyData\.\w+\.vacancies\s*=\s*", page):
            arr, _ = json.JSONDecoder().raw_decode(page, m.end())
            for a in arr:
                if a.get("id") in seen:
                    continue
                seen.add(a.get("id"))
                link = urllib.parse.urljoin("https://www.au.dk/", a.get("link") or "")
                out.append(posting(src, "au-%s" % a.get("id"), a.get("title"), link,
                                   deadline=a.get("deadline_date"), posted=a.get("registered_date"),
                                   hint=True if a.get("mode") == "phd" else None,
                                   detail=detail_from_page(link, 'class="au-vacancies-single"', 'class="au-vacancies-apply"')))
        if not seen and "EmplyData" not in page:
            raise FetchError("vacancy data block not found in page")
        return out
    return Source("AU vacancies (Emply)", url, run, uni_id="aarhus-university", expect_min=20)


# --- Aalborg University: the JSON API behind vacancies.aau.dk

def aalborg():
    url = "https://www.aaudxp-data.aau.dk/api/v1/vacancies"

    def run(src):
        arr = fetch_json(url)
        out = []
        for v in arr if isinstance(arr, list) else []:
            types = [t.lower() for t in v.get("types") or []]
            section = "phd-positions" if "phd" in types else ("scientific-positions" if "vip" in types else "technical-and-administrative-positions")
            out.append(posting(src, "aau-%s" % v.get("id"), v.get("title"),
                               "https://www.vacancies.aau.dk/%s/show-vacancy/vacancyId/%s" % (section, v.get("id")),
                               org=None, deadline=v.get("deadline"),
                               text=html_to_text((v.get("introduction") or "") + "\n" + (v.get("description") or "")),
                               hint=True if "phd" in types else None, full_text=True))
        return out
    return Source("AAU vacancies API", url, run, uni_id="aalborg-university", expect_min=10)


# --- SINTEF: own career page (JSON-LD on detail pages)

def sintef():
    url = "https://www.sintef.no/karriere-i-sintef/ledige-stillinger-i-sintef/"

    def run(src):
        page = fetch(url)
        out = []
        for a in page.split('<article class="publication">')[1:]:
            m = re.search(r'href="([^"]*/stilling/(\d+)/?)"', a)
            t = re.search(r'publication__title">\s*(.*?)\s*</h3>', a, re.S)
            if not m or not t:
                continue
            dl = re.search(r'datetime="([^"]+)"', a)
            link = urllib.parse.urljoin(url, m.group(1))
            out.append(posting(src, "sintef-%s" % m.group(2), html_to_text(t.group(1)), link,
                               deadline=dl.group(1) if dl else None, detail=detail_from_page(link)))
        if not out and "Antall treff: 0" not in page:
            raise FetchError("no job cards found in page")
        return out
    return Source("SINTEF vacancies", url, run, uni_id="sintef", expect_min=1, norway=True)


# --- FGI: Finnish state job portal valtiolle.fi (JSON of the newest ~48 state jobs)

def valtiolle():
    url = "https://valtiolle.fi/en/jobs/?format=json&includeTotal=1&limit=100"

    def run(src):
        d = fetch_json(url)
        out = []
        for j in d.get("jobs") or []:
            org = "%s %s" % (j.get("organisation_title") or "", j.get("profit_center") or "")
            uid = uni_from_org(org)
            if uid != "fgi":
                continue
            link = urllib.parse.urljoin("https://valtiolle.fi/", j.get("url") or "")
            out.append(posting(src, "valtiolle-%s" % (j.get("ext_id") or j.get("id")), j.get("title"), link,
                               uni_id="fgi", org=j.get("organisation_title"), deadline=j.get("publication_end"),
                               posted=j.get("publication_date"), detail=detail_from_page(link)))
        src.listed_override = len(d.get("jobs") or [])
        return out
    return Source("Valtiolle.fi (NLS/FGI filter)", "https://valtiolle.fi/en/jobs/", run, uni_id="fgi",
                  expect_min=10, window=True)


# --- University of Iceland: vacancies rendered on hi.is (Icelandic page lists every ad)

def iceland():
    pages = ["https://hi.is/haskolinn/mannaudur/laus-storf", "https://english.hi.is/about-ui/working-ui/vacancies"]

    def run(src):
        jobs, errs = {}, []
        for u in pages:
            try:
                page = fetch(u)
            except FetchError as e:
                errs.append(str(e))
                continue
            for chunk in re.split(r'<div class="starf ', page)[1:]:
                chunk = chunk.split("paragraph--vacancies")[0].split("block-socialsharingblock")[0]
                m = re.search(r'<h2><a href="([^"]+)">(.*?)</a></h2>', chunk, re.S)
                if not m or not m.group(2).strip():
                    continue
                sid = re.search(r"[?&]s=(\d+)", m.group(1))
                key = sid.group(1) if sid else re.sub(r"\W+", "-", m.group(2).lower())[:60]
                if key in jobs:
                    continue
                text = html_to_text('<div class="starf ' + chunk)
                jobs[key] = posting(src, "hi-%s" % key, html_to_text(m.group(2)), html.unescape(m.group(1)),
                                    deadline=deadline_from_text(text), text=text, full_text=True)
        if errs and len(errs) == len(pages):
            raise FetchError("; ".join(errs))
        if errs:
            src.warning = "; ".join(errs)
        return list(jobs.values())
    return Source("hi.is vacancies", pages[0], run, uni_id="university-of-iceland", expect_min=1)


# --- Reykjavik University: 50skills public JSON

def reykjavik():
    url = "https://static-jobs-api.50skills.app/public/ru/jobs.json"

    def run(src):
        arr = fetch_json(url)
        out = []
        for j in arr if isinstance(arr, list) else []:
            langs = j.get("languages") or []
            l = next((x for x in langs if x.get("language") == "en"), langs[0] if langs else {})
            text = html_to_text(l.get("description") or l.get("shortDescription") or "")
            out.append(posting(src, "ru-%s" % j.get("id"), l.get("title"), j.get("url"),
                               org=j.get("category"), deadline=j.get("deadline") or deadline_from_text(text),
                               text=text, full_text=True))
        return out
    return Source("50skills Reykjavik University", "https://jobs.50skills.com/ru/is", run,
                  uni_id="reykjavik-university", expect_min=1)


def build_sources():
    s = [
        varbi("lu", "lund-university"),
        varbi("uu", "uppsala-university"),
        varbi("kth", "kth-royal-institute-of-technology"),
        varbi("umu", "umea-university"),
        varbi("su", "stockholm-university"),
        varbi("ki", "karolinska-institutet"),
        varbi("miun", "mid-sweden-university"),
        varbi("hh", "halmstad-university"),
        varbi("kau", "karlstad-university"),
        varbi("oulunyliopisto", "university-of-oulu"),
        varbi("uef", "university-of-eastern-finland"),
        reachmee("chalmers", "I003", "304", [("5", "a72aeedd63ec10de71e46f8d91d0d57c", "UK"),
                                             ("2", "a88010a77db86763b030e23bda1bd2ba", "SE")], "chalmers-university-of-technology"),
        reachmee("liu", "I011", "853", [("7", "d7a66c13be778ef950c393a904293789", "UK"),
                                        ("6", "c5f766a55eafbb016232008485a24b49", "SE")], "linkoping-university"),
        reachmee("gu", "I005", "1035", [("7", "9b89bead79bb7258ad55c8d75228e5b7", "UK"),
                                        ("6", "3038fcf1516ea1184a6da70a891f87da", "SE")], "university-of-gothenburg"),
        reachmee("ltu", "I003", "583", [("5", "68a0c61034f021baa4299701b2dc5325", "SE")], "lulea-university-of-technology"),
        reachmee("slu", "I017", "1114", [("6", "107666e3b6b77a48547b7422cbb04714", "SE")], "swedish-university-of-agricultural-sciences"),
        jobbnorge(),
        sintef(),
        laura("tuni", [3, 1], "tampere-university"),
        laura("abo", [1], "abo-akademi-university"),
        talentadore_feed("utu", "3VMfJS4", ["display_language=en", "language=fi&display_language=fi"], "university-of-turku", 3),
        talentadore_feed("lut", "ky3C8S2", ["language=en"], "lut-university", 0),
        jyu(),
        vtt(),
        workday_aalto(),
        helsinki(),
        valtiolle(),
        oracle("dtu", "efzu.fa.em2.oraclecloud.com", "CX_1", "technical-university-of-denmark"),
        oracle("sdu", "fa-eosd-saasfaprod1.fa.ocs.oraclecloud.com", "CX_1001", "university-of-southern-denmark"),
        ku(),
        aarhus(),
        aalborg(),
        iceland(),
        reykjavik(),
    ]
    return s


# ---------------------------------------------------------------------------
# State, cache, output
# ---------------------------------------------------------------------------

def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def cache_path(pid):
    return os.path.join(CACHE_DIR, re.sub(r"[^A-Za-z0-9._-]+", "_", pid) + ".json")


def read_cache(pid):
    return load_json(cache_path(pid), None)


def write_cache(pid, rec):
    rec = dict(rec)
    rec["text"] = (rec.get("text") or "")[:TEXT_CACHE_CHARS]
    write_atomic(cache_path(pid), json.dumps(rec, ensure_ascii=False, indent=1))


def source_health(src, listed, state_src):
    """Return (status, error, warning) for a source that fetched without exception."""
    hist = [h["listed"] for h in state_src.get("history", []) if isinstance(h, dict)][-14:]
    typical = sorted(hist)[len(hist) // 2] if hist else None
    if listed == 0:
        if typical and typical >= 3:
            return "error", "returned 0 listings (usually about %d) - the site or parser may have changed" % typical, src.warning
        if not hist and src.expect_min >= 3:
            return "error", "returned 0 listings (expected at least %d) - the site or parser may have changed" % src.expect_min, src.warning
    warn = src.warning
    if typical and typical >= 10 and listed < 0.3 * typical:
        w = "only %d listings (usually about %d)" % (listed, typical)
        warn = "%s; %s" % (warn, w) if warn else w
    elif not hist and listed < src.expect_min:
        w = "only %d listings (expected at least %d)" % (listed, src.expect_min)
        warn = "%s; %s" % (warn, w) if warn else w
    return "ok", None, warn


def notify(new_items):
    n = len(new_items)
    titles = [one_line(p["title"])[:120] for p in new_items[:2]]
    esc = lambda s: html.escape(s, quote=True)
    lines = "".join("<text>%s</text>" % esc(t) for t in titles)
    xml = ('<toast activationType="protocol" launch="%s"><visual><binding template="ToastGeneric">'
           '<text>%s</text>%s</binding></visual></toast>'
           % (esc(TOAST_LAUNCH), esc("%d new PhD opening%s" % (n, "" if n == 1 else "s")), lines))
    ps = (
        "$ErrorActionPreference='Stop';"
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null;"
        "$x = New-Object Windows.Data.Xml.Dom.XmlDocument;"
        "$x.LoadXml('%s');"
        "$t = [Windows.UI.Notifications.ToastNotification]::new($x);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('%s').Show($t);"
    ) % (xml.replace("'", "''"), TOAST_APP_ID.replace("'", "''"))
    enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                           capture_output=True, timeout=45,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            return "toast failed: %s" % one_line(r.stderr.decode("utf-8", "replace"))[:200]
        return None
    except Exception as e:   # notification must never break the run
        return "toast failed: %s" % e


# ---------------------------------------------------------------------------
# Main run
# ---------------------------------------------------------------------------

def run_source(src):
    t = time.monotonic()
    try:
        items = src.run(src)
        return src, items, None, time.monotonic() - t
    except Exception as e:
        msg = str(e) if isinstance(e, FetchError) else "%s: %s" % (type(e).__name__, e)
        vlog("  [%s] ERROR %s" % (src.name, msg))
        if VERBOSE and not isinstance(e, FetchError):
            traceback.print_exc()
        return src, [], msg[:300], time.monotonic() - t


def run_detail(p):
    try:
        d = p["detail"]()
        return p, d, None
    except Exception as e:
        return p, None, str(e)[:200]


def main(argv=None):
    global VERBOSE
    ap = argparse.ArgumentParser(description="Daily checker for Nordic PhD openings in spectral imaging.")
    ap.add_argument("--no-notify", action="store_true", help="do not show a Windows toast")
    ap.add_argument("--verbose", action="store_true", help="print per-source details")
    args = ap.parse_args(argv)
    VERBOSE = args.verbose
    today = TODAY.isoformat()
    now = dt.datetime.now().replace(microsecond=0)

    state = load_json(STATE_PATH, {})
    state.setdefault("postings", {})
    state.setdefault("sources", {})
    state.setdefault("pending", {})
    os.makedirs(CACHE_DIR, exist_ok=True)

    sources = build_sources()
    results = {}
    with cf.ThreadPoolExecutor(max_workers=14) as ex:
        for src, items, err, secs in ex.map(run_source, sources):
            results[src.name] = (src, items, err, secs)
            vlog("  %-55s %4d listed  %5.1fs %s" % (src.name, len(items), secs, ("ERROR " + err) if err else ""))

    # ---- classify doctoral postings, decide which need a detail fetch
    seen = {}                      # id -> posting dict (doctoral only, this run)
    need_detail = []
    listed_ids = {}
    for name, (src, items, err, secs) in results.items():
        dedup = {}
        for p in items:
            dedup.setdefault(p["id"], p)
        items = list(dedup.values())
        results[name] = (src, items, err, secs)
        listed_ids[name] = set(dedup)
        for p in items:
            if not is_phd(p["title"], p["hint"], src.norway, p["text"]):
                continue
            seen[p["id"]] = p
            cached = read_cache(p["id"])
            if cached is not None:
                p["cache"] = cached
            elif p["full_text"] or not p["detail"]:
                p["cache"] = {"id": p["id"], "fetched": today, "title": p["title"], "text": p["text"],
                              "deadline": p["deadline"], "posted": p["posted"], "detail": "listing"}
                write_cache(p["id"], p["cache"])
            else:
                need_detail.append(p)

    # ---- fetch detail pages once (time-boxed; the rest is retried next run)
    deferred = 0
    if need_detail:
        vlog("  fetching %d detail pages" % len(need_detail))
        with cf.ThreadPoolExecutor(max_workers=16) as ex:
            futs = []
            for p in need_detail:
                if time.monotonic() - T0 > RUN_BUDGET:
                    p["deferred"] = True
                    deferred += 1
                    continue
                futs.append(ex.submit(lambda q: q if time.monotonic() - T0 > RUN_BUDGET else run_detail(q), p))
            for f in cf.as_completed(futs):
                res = f.result()
                if isinstance(res, dict):            # skipped because the budget ran out
                    res["deferred"] = True
                    deferred += 1
                    continue
                p, d, err = res
                if d is not None and (d.get("text") or "").strip():
                    rec = {"id": p["id"], "fetched": today, "title": p["title"], "url": p["url"],
                           "text": d["text"] if len(d["text"]) >= len(p["text"]) else p["text"] + "\n" + d["text"],
                           "deadline": d.get("deadline"), "posted": d.get("posted"), "detail": "page"}
                    write_cache(p["id"], rec)
                    p["cache"] = rec
                    state["pending"].pop(p["id"], None)
                else:
                    tries = state["pending"].get(p["id"], 0) + 1
                    state["pending"][p["id"]] = tries
                    vlog("  detail failed (%d/%d) %s: %s" % (tries, DETAIL_MAX_ATTEMPTS, p["id"], err or "empty text"))
                    if tries >= DETAIL_MAX_ATTEMPTS:      # give up: use the listing text
                        rec = {"id": p["id"], "fetched": today, "title": p["title"], "url": p["url"],
                               "text": p["text"], "deadline": None, "posted": None, "detail": "failed: %s" % (err or "empty")}
                        write_cache(p["id"], rec)
                        p["cache"] = rec
                        state["pending"].pop(p["id"], None)
                    else:
                        p["deferred"] = True

    # ---- update state
    postings = state["postings"]
    new_this_run = []
    src_stats = {}
    for name, (src, items, err, secs) in results.items():
        src_stats[name] = {"listed": len(items), "phd": 0, "matched": 0}
    new_ids = set()
    for pid, p in seen.items():
        src_stats[p["source"]]["phd"] += 1
        if p.get("deferred") or "cache" not in p:
            continue
        c = p["cache"]
        text = c.get("text") or p["text"]
        relevance, matched = classify(p["title"], text)
        topics = classify_topics(p["title"], text)
        rec = postings.get(pid)
        if rec is None:
            rec = {"first_seen": today}
            postings[pid] = rec
            new_ids.add(pid)
        rec.update({
            "title": p["title"], "org": p["org"], "uni_id": p["uni_id"], "country": p["country"], "url": p["url"],
            "deadline": p["deadline"] or c.get("deadline") or rec.get("deadline"),
            "posted": p["posted"] or c.get("posted") or rec.get("posted"),
            "last_seen": today, "active": True, "relevance": relevance, "matched": matched,
            "topics": topics,
            "snippet": snippet(text) if (relevance or topics) else "", "source": p["source"], "ref": ref_number(text),
        })
        rec.pop("inactive_since", None)

    # Same opening advertised twice (e.g. separate English and Swedish ads with one
    # reference number): keep the English-looking one, hide the other.
    groups = {}
    for pid, rec in postings.items():
        rec.pop("dup_of", None)
        if rec.get("ref") and rec.get("uni_id"):
            groups.setdefault((rec["uni_id"], rec["ref"]), []).append(pid)
    for ids in groups.values():
        if len(ids) < 2:
            continue
        ids.sort(key=lambda i: (not postings[i].get("active"),
                                -len(ENGLISH_WORDS.findall(postings[i].get("title") or "")), i))
        postings[ids[0]]["first_seen"] = min(postings[i].get("first_seen") or today for i in ids)
        for i in ids[1:]:
            postings[i]["dup_of"] = ids[0]
        if any(i not in new_ids for i in ids):      # opening was already known
            new_ids.difference_update(ids)
    for pid in seen:
        rec = postings.get(pid)
        if rec and rec.get("last_seen") == today and (rec.get("relevance") or rec.get("topics")) and not rec.get("dup_of"):
            src_stats[rec["source"]]["matched"] += 1
            if pid in new_ids:
                new_this_run.append(dict(rec, id=pid))

    failed_sources = {n for n, (s, i, e, _) in results.items() if e}
    for pid in list(postings):
        rec = postings[pid]
        if rec.get("last_seen") == today and pid in seen:
            continue
        src_name = rec.get("source")
        if src_name in failed_sources or src_name not in results:
            continue                         # do not mark closed because a source failed
        src = results[src_name][0]
        if pid in listed_ids.get(src_name, ()):
            if pid not in seen:              # still listed but no longer judged doctoral
                postings.pop(pid)
            continue                         # still listed (e.g. detail deferred)
        if src.window and rec.get("deadline") and rec["deadline"] >= today:
            continue                         # window source: not shown any more, but still open
        if rec.get("active", True):
            rec["active"] = False
            rec["inactive_since"] = today
    # prune (never while a posting is still listed, so it cannot come back as "new")
    cutoff = (TODAY - dt.timedelta(days=DROP_AFTER_DAYS)).isoformat()
    for pid in list(postings):
        rec = postings[pid]
        if rec.get("active"):
            continue
        old_inactive = (rec.get("inactive_since") or today) < cutoff
        old_deadline = rec.get("deadline") and rec["deadline"] < cutoff
        if old_inactive or old_deadline:
            postings.pop(pid)
            try:
                os.remove(cache_path(pid))
            except OSError:
                pass
    for pid in list(state["pending"]):
        if pid not in seen:
            state["pending"].pop(pid, None)

    # ---- source health
    meta_sources = []
    for src in sources:
        s, items, err, secs = results[src.name]
        st = state["sources"].setdefault(src.name, {})
        listed = getattr(src, "listed_override", None)
        listed = len(items) if listed is None else listed
        if err:
            status, error, warning = "error", err, src.warning
        else:
            status, error, warning = source_health(src, listed, st)
            if status == "ok":
                hist = st.setdefault("history", [])
                hist.append({"date": today, "listed": listed})
                del hist[:-30]
        st["last_status"] = status
        st["last_error"] = error
        meta_sources.append({"name": src.name, "url": src.url, "status": status, "listed": listed,
                             "phd": src_stats[src.name]["phd"], "matched": src_stats[src.name]["matched"],
                             "error": error, "warning": warning})

    # ---- outputs
    matched_all = []
    for pid, rec in postings.items():
        if not (rec.get("relevance") or rec.get("topics")) or rec.get("dup_of"):
            continue
        tp = dict(rec.get("topics") or {})
        if rec.get("relevance"):
            tp = dict({"spectral": rec.get("matched") or []}, **tp)
        matched_all.append({
            "id": pid, "title": rec.get("title"), "org": rec.get("org"), "uni_id": rec.get("uni_id"),
            "country": rec.get("country"), "url": rec.get("url"), "deadline": rec.get("deadline"),
            "posted": rec.get("posted"), "first_seen": rec.get("first_seen"), "last_seen": rec.get("last_seen"),
            "active": bool(rec.get("active")), "relevance": rec.get("relevance"), "matched": rec.get("matched") or [],
            "snippet": rec.get("snippet") or "", "source": rec.get("source"),
            "topics": tp,
        })
    matched_all.sort(key=lambda r: (not r["active"], r["relevance"] != "core", r["deadline"] or "9999", r["title"] or ""))
    new_today = sum(1 for r in matched_all if r["first_seen"] == today)
    meta = {"checked": now.isoformat(), "sources": meta_sources, "new_today": new_today,
            "new_this_run": len(new_this_run), "deferred_details": deferred}
    js = ("// Generated by check_openings.py\n"
          "window.OPENINGS_META = %s;\n"
          "window.OPENINGS = %s;\n") % (json.dumps(meta, ensure_ascii=True), json.dumps(matched_all, ensure_ascii=True))
    write_atomic(OUT_PATH, js)
    state["last_run"] = now.isoformat()
    write_atomic(STATE_PATH, json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True))

    # ---- summary, log, toast
    n_ok = sum(1 for m in meta_sources if m["status"] == "ok")
    n_phd = sum(m["phd"] for m in meta_sources)
    n_matched = sum(1 for r in matched_all if r["active"])
    line = "%s sources ok %d/%d, phd %d, matched %d, new %d" % (
        now.strftime("%Y-%m-%d %H:%M"), n_ok, len(meta_sources), n_phd, n_matched, len(new_this_run))
    bad = ["%s (%s)" % (m["name"], m["error"]) for m in meta_sources if m["status"] != "ok"]
    if bad:
        line += " | errors: " + "; ".join(bad)
    if deferred:
        line += " | %d detail pages deferred" % deferred
    toast_err = None
    if new_this_run and not args.no_notify:
        new_this_run.sort(key=lambda r: (r["relevance"] != "core", r.get("deadline") or "9999"))
        toast_err = notify(new_this_run)
        if toast_err:
            line += " | " + toast_err
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line)
    if VERBOSE:
        for m in meta_sources:
            print("  %-6s %-55s listed %4d  phd %3d  matched %2d  %s%s" % (
                m["status"], m["name"], m["listed"], m["phd"], m["matched"], m["error"] or "",
                (" WARN " + m["warning"]) if m["warning"] else ""))
        for r in matched_all:
            if r["active"]:
                print("  [%s] %s | %s | deadline %s | %s" % (r["relevance"], r["title"][:90], r["uni_id"],
                                                             r["deadline"], ", ".join(r["matched"])))
        print("  elapsed %.0f s" % (time.monotonic() - T0))
    return 0


if __name__ == "__main__":
    try:
        if sys.stdout is not None:
            try:
                sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:
        try:
            os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write("%s FATAL %s: %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M"), type(exc).__name__, exc))
        except Exception:
            pass
        if sys.stderr is not None:          # None under pythonw.exe
            traceback.print_exc()
        sys.exit(1)
