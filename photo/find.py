"""Lists freely licensed Wikimedia Commons photos and saves small previews to photo/out/."""
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

UA = {"User-Agent": "media-research/1.0"}
OUT = Path("photo/out")
OUT.mkdir(parents=True, exist_ok=True)


def fetch(url):
    for k in range(4):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read()
        except Exception as e:
            print(e)
            time.sleep(3 + 5 * k)


def query(**kw):
    body = fetch("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(
        dict(action="query", format="json", prop="imageinfo", iiprop="url|size|extmetadata", iiurlwidth=500, **kw)))
    return json.loads(body or b"{}").get("query", {}).get("pages", {}).values()


pages = {}
for y in (2009, 2010, 2011, 2012, 2013, 2018):
    for p in query(generator="categorymembers", gcmtitle=f"Category:Cristiano Ronaldo in {y}", gcmtype="file", gcmlimit=40):
        pages[p["title"]] = p
for q in ("Cristiano Ronaldo Real Madrid", "Cristiano Ronaldo portrait"):
    for p in query(generator="search", gsrsearch=q, gsrnamespace=6, gsrlimit=30):
        pages[p["title"]] = p
rows = []
for t, p in pages.items():
    i = (p.get("imageinfo") or [{}])[0]
    m = i.get("extmetadata", {})
    g = lambda k: re.sub("<[^>]+>", "", m.get(k, {}).get("value", "")).strip()[:120]
    if not t.lower().endswith((".jpg", ".jpeg", ".png")) or "onaldo" not in t + g("ImageDescription") or i["width"] < 700:
        continue
    n = len(rows)
    img = fetch(i["thumburl"])
    if img:
        (OUT / f"{n:02d}.jpg").write_bytes(img)
    rows.append(dict(n=n, title=t, w=i["width"], h=i["height"], lic=g("LicenseShortName"), by=g("Artist"),
                     date=g("DateTimeOriginal"), url=i["url"], page=i["descriptionurl"], desc=g("ImageDescription")))
    if n >= 59:
        break
    time.sleep(.4)
(OUT / "list.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
