"""Fetch each professor's most recent publications from OpenAlex.

Reads research/faculty_g*.json, which the faculty research pass wrote, and
writes research/pubs_cache.json. build_data.py merges both into site/data.js.

How a professor is matched:
1. The university is resolved once to an OpenAlex institution id. The ids are
   kept in research/openalex_institutions.json, which you can edit by hand.
2. The professor's name is looked up with OpenAlex author autocomplete, limited
   to authors who were ever affiliated with that institution. If the research
   pass found an ORCID, that is tried first.
3. The newest journal articles, conference papers and preprints from 2022 on
   are kept, at most 3, with errata and front matter removed.

Cost: no API key is used. Autocomplete is free; each publication query costs
$0.0001 of the shared free budget of $0.10 a day, so a full run of about 530
professors costs about $0.05. The script stops cleanly when the budget runs
low; run it again the next day and it resumes from the cache.

Usage:
  python fetch_pubs.py            fetch the professors that are missing or older than 30 days
  python fetch_pubs.py --refresh  fetch everyone again
  python fetch_pubs.py --only <university-id>
"""
import datetime
import glob
import html
import json
import os
import re
import ssl
import sys
import time
import unicodedata
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RESEARCH = os.path.join(HERE, "research")
CACHE = os.path.join(RESEARCH, "pubs_cache.json")
INST_FILE = os.path.join(RESEARCH, "openalex_institutions.json")
API = "https://api.openalex.org"
UA = "phd-list-local/1.0 (personal university comparison page)"
MAX_AGE_DAYS = 30
MIN_BUDGET_USD = 0.003
KEEP = 3
JUNK = re.compile(r"^(correction|corrigendum|erratum|retraction|retracted|front matter|back matter|cover|table of contents|"
                  r"editorial|preface|index|issue information|masthead|author index|committee|reviewers)\b", re.I)


def _ssl_context():
    ctx = ssl.create_default_context()
    for c in (os.environ.get("SSL_CERT_FILE") or "",
              os.path.join(sys.prefix, "Library", "ssl", "cacert.pem"),
              os.path.join(sys.prefix, "Lib", "site-packages", "certifi", "cacert.pem"),
              os.path.join(sys.prefix, "ssl", "cacert.pem")):
        if c and os.path.isfile(c):
            try:
                ctx.load_verify_locations(c)
            except Exception:
                pass
    return ctx


OPENER = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ssl_context()))
budget = {"remaining": None, "calls": 0, "spent": 0.0}


class BudgetLow(Exception):
    pass


def get(path, params):
    if budget["remaining"] is not None and budget["remaining"] < MIN_BUDGET_USD:
        raise BudgetLow()
    url = API + path + "?" + urllib.parse.urlencode(params, safe=":|,")
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with OPENER.open(req, timeout=30) as r:
                rem = r.headers.get("X-RateLimit-Remaining-USD")
                cost = r.headers.get("X-RateLimit-Cost-USD")
                if rem is not None:
                    budget["remaining"] = float(rem)
                if cost:
                    budget["spent"] += float(cost)
                budget["calls"] += 1
                data = json.loads(r.read().decode("utf-8"))
            time.sleep(0.12)
            return data
        except urllib.error.HTTPError as e:
            if e.code == 429:
                # Either the per-second rate limit (wait and retry) or the daily budget (stop).
                rem = e.headers.get("X-RateLimit-Remaining-USD")
                body = e.read().decode("utf-8", "replace")[:400].lower()
                if (rem is not None and float(rem) < MIN_BUDGET_USD) or "daily" in body or "budget" in body:
                    budget["remaining"] = 0.0
                    raise BudgetLow()
                time.sleep(3 * (attempt + 1))
                continue
            if e.code >= 500:
                time.sleep(2 * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("OpenAlex did not answer: " + url)


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("ø", "o").replace("Ø", "O").replace("æ", "ae").replace("ð", "d").replace("þ", "th")
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split()


def short_id(u):
    return (u or "").rsplit("/", 1)[-1]


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load_faculty():
    unis = {}
    for fn in sorted(glob.glob(os.path.join(RESEARCH, "faculty_g*.json")), key=lambda p: int(re.search(r"g(\d+)\.json$", p).group(1))):
        d = load_json(fn, {})
        for uid, v in d.items():
            if isinstance(v, dict) and v.get("faculty"):
                unis[uid] = v
    return unis


def resolve_institution(uid, name, insts):
    if uid in insts and insts[uid].get("id"):
        return insts[uid]["id"]
    q = re.sub(r"\s*\(.*?\)", "", name).strip()
    res = get("/autocomplete/institutions", {"q": q}).get("results") or []
    if not res:
        insts[uid] = {"university": name, "id": None, "matched": None}
        return None
    top = res[0]
    insts[uid] = {"university": name, "id": short_id(top["id"]), "matched": top.get("display_name"),
                  "hint": top.get("hint")}
    return insts[uid]["id"]


def name_variants(name):
    parts = [p for p in re.split(r"\s+", name.strip()) if p]
    out = [name.strip()]
    if len(parts) > 2:
        out.append(parts[0] + " " + parts[-1])
    return out


def last_name_ok(cand, name):
    a, b = norm(cand), norm(name)
    return bool(a and b) and (a[-1] == b[-1] or b[-1] in a)


def find_author(prof, inst_id, inst_name):
    orcid = (prof.get("orcid") or "").strip()
    m = re.search(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", orcid)
    if m:
        res = get("/authors", {"filter": "orcid:" + m.group(0),
                               "select": "id,display_name,works_count,cited_by_count,orcid"}).get("results") or []
        if res:
            r = res[0]
            return {"ids": [short_id(r["id"])], "name": r["display_name"], "works": r.get("works_count"),
                    "cited": r.get("cited_by_count"), "orcid": m.group(0), "match": "orcid"}
    cands = []
    names = [prof["name"]] + [n for n in prof.get("alt_names") or [] if n]
    for q in [v for n in names for v in name_variants(n)]:
        params = {"q": q}
        if inst_id:
            params["filter"] = "affiliations.institution.id:" + inst_id
        cands = [c for c in (get("/autocomplete/authors", params).get("results") or [])
                 if any(last_name_ok(c.get("display_name", ""), n) for n in names)]
        if cands:
            break
    if not cands and inst_name:
        # Last known institution only, without the filter, matched on the exact institution name.
        want = norm(inst_name)
        for q in name_variants(prof["name"]):
            res = get("/autocomplete/authors", {"q": q}).get("results") or []
            cands = [c for c in res if last_name_ok(c.get("display_name", ""), prof["name"])
                     and norm((c.get("hint") or "").split(",")[0]) == want]
            if cands:
                break
    if not cands:
        return None
    cands.sort(key=lambda c: -(c.get("works_count") or 0))
    best = cands[0]
    # OpenAlex sometimes splits one person into several profiles; keep the same-name ones.
    ids = [short_id(c["id"]) for c in cands if norm(c.get("display_name")) == norm(best.get("display_name"))][:4]
    ext = best.get("external_id") or ""
    return {"ids": ids, "name": best.get("display_name"), "works": best.get("works_count"),
            "cited": best.get("cited_by_count"), "orcid": short_id(ext) if "orcid" in ext else None,
            "match": "institution"}


def clean_title(t):
    t = html.unescape(re.sub(r"<[^>]+>", "", t or "")).strip()
    return re.sub(r"\s+", " ", t)


def recent_works(ids, inst_id=None):
    """Newest papers. OpenAlex sometimes credits a paper to the wrong person with
    the same name, so papers where this author is listed at a different
    institution are only used when too few others exist."""
    res = get("/works", {
        "filter": "author.id:%s,publication_year:2022-%d,type:article|preprint|review|book-chapter,is_paratext:false"
                  % ("|".join(ids), datetime.date.today().year + 1),
        "sort": "publication_date:desc",
        "per-page": "30",
        "select": "id,doi,title,publication_year,publication_date,type,primary_location,authorships",
    }).get("results") or []
    idset = {"https://openalex.org/" + i for i in ids}
    want = "https://openalex.org/" + inst_id if inst_id else None
    seen, out, other = {}, [], []
    for w in res:
        title = clean_title(w.get("title"))
        if not title or JUNK.search(title):
            continue
        key = " ".join(norm(title))[:120]
        loc = w.get("primary_location") or {}
        src = (loc.get("source") or {}).get("display_name")
        if src and src.startswith("arXiv"):
            src = "arXiv"
        item = {"title": title, "year": w.get("publication_year"), "date": w.get("publication_date"),
                "venue": src, "type": w.get("type"),
                "url": w.get("doi") or loc.get("landing_page_url") or w.get("id")}
        insts = set()
        for a in w.get("authorships") or []:
            if (a.get("author") or {}).get("id") in idset:
                insts |= {i.get("id") for i in a.get("institutions") or []}
        if want and insts and want not in insts:
            if key not in seen:
                other.append(item)
            continue
        if key in seen:
            # Prefer the published version over its preprint.
            i = seen[key]
            if out[i]["type"] == "preprint" and item["type"] != "preprint":
                out[i] = item
            continue
        seen[key] = len(out)
        out.append(item)
    if len(out) < 2:
        out += [o for o in other if " ".join(norm(o["title"]))[:120] not in seen][:KEEP - len(out)]
    for o in out:
        o.pop("type", None)
    return out[:KEEP]


def main():
    args = sys.argv[1:]
    refresh = "--refresh" in args
    only = args[args.index("--only") + 1] if "--only" in args else None
    unis = load_faculty()
    if not unis:
        print("No research/faculty_g*.json files yet.")
        return
    cache = load_json(CACHE, {})
    insts = load_json(INST_FILE, {})
    today = datetime.date.today()
    done = matched = skipped = 0
    try:
        for uid, u in unis.items():
            if only and uid != only:
                continue
            inst_id = resolve_institution(uid, u.get("university") or uid, insts)
            inst_name = (insts.get(uid) or {}).get("matched")
            for prof in u["faculty"]:
                if not prof.get("name"):
                    continue
                key = uid + "|" + prof["name"]
                old = cache.get(key)
                if old and not refresh:
                    try:
                        age = (today - datetime.date.fromisoformat(old.get("fetched", "2000-01-01"))).days
                    except ValueError:
                        age = 999
                    if age < MAX_AGE_DAYS:
                        skipped += 1
                        continue
                a = find_author(prof, inst_id, inst_name)
                entry = {"fetched": today.isoformat(), "university": u.get("university"), "name": prof["name"]}
                if a:
                    entry.update({"openalex_ids": a["ids"], "openalex_name": a["name"], "works_count": a["works"],
                                  "cited_by_count": a["cited"], "orcid": a["orcid"], "match": a["match"],
                                  "recent": recent_works(a["ids"], inst_id)})
                    matched += 1
                else:
                    entry.update({"openalex_ids": [], "recent": [], "match": None})
                cache[key] = entry
                done += 1
                if done % 10 == 0:
                    save_json(CACHE, cache)
                    save_json(INST_FILE, insts)
                    print("  %d fetched, %d matched, budget left $%s" % (done, matched, budget["remaining"]))
    except BudgetLow:
        print("Stopped: the free OpenAlex budget for today is nearly used up. Run again tomorrow to continue.")
    finally:
        save_json(CACHE, cache)
        save_json(INST_FILE, insts)
    total = sum(len(u["faculty"]) for u in unis.values())
    have = sum(1 for k, v in cache.items() if v.get("recent"))
    print("fetched %d (matched %d), skipped %d cached | cache: %d entries, %d with recent papers, of %d professors | "
          "%d API calls, spent $%.4f, left $%s" % (done, matched, skipped, len(cache), have, total,
                                                   budget["calls"], budget["spent"], budget["remaining"]))


if __name__ == "__main__":
    main()
