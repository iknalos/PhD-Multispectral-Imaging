"""Merge research/batch*.json + research/ranks*.json + research/ee_subject*.json into site/data.js.

Run:  python build_data.py
Edit the JSON files in research/ (not data.js) when a deadline or GRE rule changes,
then re-run this script.
batch1-19 = US programs, batch20+ = Nordic/European universities (area "Europe").
It also writes site/fellowships.js from research/fellowships.json, and, only when the private
research/fellowships_private.json exists, site/fellowships_me.js (both private files are gitignored).
"""
import datetime
import difflib
import glob
import json
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
RESEARCH = os.path.join(HERE, "research")
OUT = os.path.join(HERE, "site", "data.js")
MAX_ROWS = 100  # per area
GRE_OK = {"Not considered", "Optional", "Required"}
US_NAMES = {"", "us", "usa", "united states", "united states of america"}
FELLOW_PUBLIC = os.path.join(RESEARCH, "fellowships.json")
FELLOW_PRIVATE = os.path.join(RESEARCH, "fellowships_private.json")
PERSONAL_KEYS = ("me", "me_reason", "india_only")  # never written to the public file


def norm(name):
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower().replace("&", "and").replace("ø", "o").replace("æ", "ae").replace("ð", "d").replace("þ", "th")
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"\b(the|of|at|in)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def fmt_rank(r):
    if r is None or r == "":
        return None
    s = str(r).strip()
    tie = s.startswith("=") or s.endswith("=") or "tie" in s.lower()
    m = re.search(r"\d+(\s*-\s*\d+)?", s)
    if not m:
        return s
    core = m.group(0).replace(" ", "")
    return "#" + core + (" tie" if tie and "-" not in core else "")


def load_faculty():
    """research/faculty_g*.json (4 professors per university) + research/pubs_cache.json (OpenAlex)."""
    fac = {}
    for path in sorted(glob.glob(os.path.join(RESEARCH, "faculty_g*.json")), key=lambda p: int(re.search(r"g(\d+)\.json$", p).group(1))):
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except ValueError as e:
            print("WARNING: %s is not valid JSON yet (%s), skipped" % (os.path.basename(path), e))
            continue
        for uid, v in d.items():
            if isinstance(v, dict) and v.get("faculty"):
                fac[uid] = v
    try:
        with open(os.path.join(RESEARCH, "pubs_cache.json"), encoding="utf-8") as f:
            pubs = json.load(f)
    except (OSError, ValueError):
        pubs = {}
    return fac, pubs


def faculty_rows(uid, entry, pubs):
    out = []
    for p in entry.get("faculty") or []:
        if not isinstance(p, dict) or not p.get("name"):
            continue
        name = re.sub(r"^(prof\.?|professor|dr\.?)\s+", "", p["name"].strip(), flags=re.I)
        pc = pubs.get(uid + "|" + p["name"]) or {}
        scholar = p.get("scholar_url")
        if scholar and not re.match(r"^https?://scholar\.google\.[a-z.]+/citations\?(.*&)?user=[\w-]{12}", scholar):
            scholar = None
        ids = pc.get("openalex_ids") or []
        out.append({
            "name": name,
            "title": p.get("title"),
            "lab": p.get("lab"),
            "focus": p.get("focus"),
            "relevance": p.get("relevance"),
            "url": p.get("profile_url") or p.get("lab_url"),
            "profile_url": p.get("profile_url"),
            "lab_url": p.get("lab_url"),
            "scholar_url": scholar,
            "orcid": p.get("orcid") or pc.get("orcid"),
            "pubs_url": p.get("pubs_url"),
            "openalex_url": ("https://openalex.org/authors/" + ids[0]) if ids else None,
            "works_count": pc.get("works_count"),
            "cited_by_count": pc.get("cited_by_count"),
            "recent": pc.get("recent") or [],
            "pubs_checked": pc.get("fetched"),
        })
    return out


def main():
    fac, pubs = load_faculty()
    # batch files load in name order; a later file with the same id overrides
    # field by field (non-null values win), so follow-up/fix batches patch entries
    by_id = {}
    files = sorted(glob.glob(os.path.join(RESEARCH, "batch*.json")),
                   key=lambda p: int(re.search(r"(\d+)", os.path.basename(p)).group(1)))
    for path in files:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for u in data:
            uid = u.get("id") or re.sub(r"[^a-z0-9]+", "-", u.get("university", "").lower()).strip("-")
            u["id"] = uid
            if uid in by_id:
                base = by_id[uid]
                for k, v in u.items():
                    if v not in (None, "", []):
                        if k == "sources":
                            v = list(dict.fromkeys((base.get("sources") or []) + v))
                        base[k] = v
            else:
                by_id[uid] = u
    rows = list(by_id.values())

    ranks = {}
    for rp in sorted(glob.glob(os.path.join(RESEARCH, "ranks*.json"))):
        with open(rp, encoding="utf-8") as f:
            ranks.update({k: v for k, v in json.load(f).items() if not k.startswith("_")})
    rank_keys = {norm(k): k for k in ranks}

    ee = {}
    for ep in sorted(glob.glob(os.path.join(RESEARCH, "ee_subject*.json"))):
        with open(ep, encoding="utf-8") as f:
            ee.update({norm(k): v for k, v in json.load(f).items() if not k.startswith("_")})
    today = datetime.date.today()

    problems, out, seen = [], [], set()
    for u in rows:
        name = u.get("university", "").strip()
        uid = u.get("id") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if uid in seen:
            problems.append("duplicate id %s" % uid)
            continue
        seen.add(uid)
        country = (u.get("country") or "").strip()
        area = u.get("area") or ("US" if country.lower() in US_NAMES else "Europe")
        kind = u.get("type") or "university"

        # rankings (institutes are not ranked)
        key = rank_keys.get(norm(name))
        if key is None:
            close = difflib.get_close_matches(norm(name), list(rank_keys), n=1, cutoff=0.85)
            key = rank_keys[close[0]] if close else None
        rk = ranks.get(key, {}) if key else {}
        if not key and kind != "institute":
            problems.append("no ranks entry for %s" % name)
        qs, qs_note = rk.get("qs2027"), None
        if not qs and rk.get("qs2026"):
            qs, qs_note = rk["qs2026"], "QS 2026 value, 2027 not found"
        qs = str(qs).strip() if qs else None
        if qs and qs.upper().startswith("NR"):
            qs = "NR"
        # dept rank = QS subject ranking, Electrical & Electronic Engineering 2026 (world rank)
        dept = fmt_rank(ee.get(norm(name)) or ee.get(norm(key or "")))
        usn = fmt_rank(rk.get("usnews_ee"))

        gre = u.get("gre")
        if gre not in GRE_OK:
            if gre:
                problems.append("%s: unexpected gre value %r" % (name, gre))
            gre = None
        dl = u.get("deadline")
        if dl and not re.match(r"^\d{4}-\d{2}-\d{2}$", str(dl)):
            problems.append("%s: bad deadline %r" % (name, dl))
            dl = None
        cycle = u.get("deadline_cycle")
        estimated = False
        if dl:
            d = datetime.date(*map(int, dl.split("-")))
            # a date copied from last cycle that is already past: assume same day next year
            while d < today and cycle and "2027" in cycle and "not posted" in cycle:
                d = d.replace(year=d.year + 1)
                estimated = True
            if estimated:
                cycle = "Estimated: last cycle was %s, same date assumed for Fall 2027" % dl
                dl = d.isoformat()
        try:
            fit = int(u.get("fit") or 0)
        except (TypeError, ValueError):
            fit = 0
        openpos = []
        for p in u.get("open_positions") or []:
            if not isinstance(p, dict) or not p.get("title"):
                continue
            pd = p.get("deadline")
            if pd and not re.match(r"^\d{4}-\d{2}-\d{2}$", str(pd)):
                problems.append("%s: bad open_positions deadline %r" % (name, pd))
                pd = None
            openpos.append({"title": p["title"], "url": p.get("url"), "deadline": pd, "note": p.get("note")})

        out.append({
            "id": uid,
            "university": name,
            "area": area,
            "type": kind,
            "city": u.get("city"),
            "state": (u.get("state") or "").upper()[:2] if area == "US" else "",
            "country": country if area != "US" else "USA",
            "program": u.get("program"),
            "alt_programs": u.get("alt_programs"),
            "labs": faculty_rows(uid, fac[uid], pubs) if uid in fac else
                    [l for l in (u.get("labs") or []) if isinstance(l, dict) and l.get("name")],
            "faculty_note": (fac.get(uid) or {}).get("notes"),
            "gre": gre,
            "gre_note": u.get("gre_note"),
            "deadline": dl,
            "deadline_note": u.get("deadline_note"),
            "deadline_cycle": cycle,
            "deadline_estimated": estimated,
            "usnews_ee": usn,
            "fee": u.get("fee"),
            "salary": u.get("salary"),
            "jobs_url": u.get("jobs_url"),
            "jobs_platform": u.get("jobs_platform"),
            "open_positions": openpos,
            "fit": fit,
            "fit_reason": u.get("fit_reason"),
            "admissions_url": u.get("admissions_url"),
            "sources": list(dict.fromkeys((u.get("sources") or []) + (rk.get("sources") or []))),
            "notes": u.get("notes"),
            "qs": qs,
            "qs_note": qs_note,
            "dept_rank": dept,
        })

    def qs_num(x):
        m = re.search(r"\d+", x["qs"] or "")
        return int(m.group(0)) if m else 99999

    kept, dropped = [], [x for x in out if x["fit"] < 2]
    for area in ("US", "Europe"):
        rows_a = [x for x in out if x["fit"] >= 2 and x["area"] == area]
        rows_a.sort(key=lambda x: (-x["fit"], qs_num(x), x["university"]))
        kept += rows_a[:MAX_ROWS]
        dropped += rows_a[MAX_ROWS:]
    kept.sort(key=lambda x: (-x["fit"], qs_num(x), x["university"]))

    meta = {
        "researched": datetime.date.today().isoformat(),
        "dept_rank_label": "QS World University Rankings by Subject 2026, Electrical & Electronic Engineering (world rank, top 550 published)",
        "dropped": [x["university"] for x in dropped],
    }
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("// Generated by build_data.py; edit research/*.json and re-run instead of editing this file.\n")
        f.write("window.META = " + json.dumps(meta, ensure_ascii=False, indent=1) + ";\n")
        f.write("window.UNIS = " + json.dumps(kept, ensure_ascii=False, indent=1) + ";\n")

    nf = [x for x in kept if x["university"] and any(l.get("title") for l in x["labs"])]
    print("faculty: %d of %d kept rows have the 4-professor research, %d professors, %d with Google Scholar, %d with recent papers" % (
        len(nf), len(kept), sum(len(x["labs"]) for x in nf),
        sum(1 for x in nf for l in x["labs"] if l.get("scholar_url")),
        sum(1 for x in nf for l in x["labs"] if l.get("recent"))))
    print("rows in research: %d | kept: %d (US %d, Europe %d) | dropped: %d" % (
        len(out), len(kept), sum(x["area"] == "US" for x in kept), sum(x["area"] == "Europe" for x in kept), len(dropped)))
    if dropped:
        print("dropped:", ", ".join("%s (fit %d)" % (x["university"], x["fit"]) for x in dropped))
    for area in ("US", "Europe"):
        rows_a = [x for x in kept if x["area"] == area]
        keys = ("qs", "dept_rank", "gre", "deadline", "fee") if area == "US" else ("qs", "dept_rank", "salary", "jobs_url")
        for k in keys:
            missing = [x["university"] for x in rows_a if not x[k] and not (k == "qs" and x["type"] == "institute")]
            print("%-6s missing %-9s %3d %s" % (area, k, len(missing), ("| " + ", ".join(missing[:12])) if missing else ""))
    for p in problems:
        print("WARN", p)
    build_fellowships()


def build_fellowships():
    """Public list -> site/fellowships.js. Private verdicts and citizenship-specific scholarships ->
    site/fellowships_me.js, which .gitignore keeps off GitHub, so the live site never shows them."""
    if not os.path.exists(FELLOW_PUBLIC):
        return
    with open(FELLOW_PUBLIC, encoding="utf-8") as f:
        pub = json.load(f)
    rows = [{k: v for k, v in x.items() if k not in PERSONAL_KEYS} for x in pub.get("fellowships", [])]
    site = os.path.dirname(OUT)
    with open(os.path.join(site, "fellowships.js"), "w", encoding="utf-8") as f:
        f.write("// Generated by build_data.py from research/fellowships.json; edit that file and re-run.\n")
        f.write("window.FELLOWSHIPS_META = " + json.dumps({"checked": pub.get("checked")}, ensure_ascii=False) + ";\n")
        f.write("window.FELLOWSHIPS = " + json.dumps(rows, ensure_ascii=False, indent=1) + ";\n")
    priv = {}
    if os.path.exists(FELLOW_PRIVATE):
        with open(FELLOW_PRIVATE, encoding="utf-8") as f:
            priv = json.load(f)
        with open(os.path.join(site, "fellowships_me.js"), "w", encoding="utf-8") as f:
            f.write("// PRIVATE: generated from research/fellowships_private.json and kept off GitHub by .gitignore.\n")
            f.write("window.FELLOWSHIPS_ME = " + json.dumps(priv, ensure_ascii=False, indent=1) + ";\n")
    ids = [x["id"] for x in rows] + [x["id"] for x in priv.get("entries", [])]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    orphan = sorted(set(priv.get("me", {})) - set(ids))
    print("fellowships: %d public, %d private-only, %d with my verdict%s%s" % (
        len(rows), len(priv.get("entries", [])), len(priv.get("me", {})),
        (" | WARN duplicate ids: " + ", ".join(dup)) if dup else "",
        (" | WARN verdicts for unknown ids: " + ", ".join(orphan)) if orphan else ""))


if __name__ == "__main__":
    main()
