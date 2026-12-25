"""Footage and photo lookup for hand-made Reels (reads stock/request.json, writes stock/out/)."""
import io, json, re, subprocess, time
import requests
from PIL import Image, ImageDraw
from .config import ROOT
from .video import PIXABAY_KEY, UA
OUT = ROOT / "stock" / "out"
W = "https://commons.wikimedia.org/w/api.php"


def get(url, **kw):
    for n in range(5):
        r = requests.get(url, timeout=120, **kw)
        if r.status_code != 429:
            break
        time.sleep(8 * (n + 1))
    r.raise_for_status()
    return r


def pix(kind, **p):
    return get("https://pixabay.com/api/" + kind, params={"key": PIXABAY_KEY, "safesearch": "true", **p}).json()["hits"]


def sheet(name, cells):
    im = Image.new("RGB", (1500, 3 * 270)); d = ImageDraw.Draw(im)
    for k, (u, label) in enumerate(cells[:15]):
        try:
            t = Image.open(io.BytesIO(get(u, headers=UA).content)).convert("RGB")
        except Exception as e:
            print(label, e); continue
        t.thumbnail((296, 235)); x, y = k % 5 * 300, k // 5 * 270
        im.paste(t, (x, y)); d.text((x + 2, y + 240), label, fill="yellow")
    im.save(OUT / f"{name}.jpg", quality=80)


def commons(**p):
    pages = get(W, headers=UA, params={"action": "query", "format": "json", "prop": "imageinfo", "iiprop": "url|size|extmetadata", **p}).json()
    return list(pages.get("query", {}).get("pages", {}).values())


def main():
    req = json.loads((ROOT / "stock" / "request.json").read_text()); OUT.mkdir(parents=True, exist_ok=True)
    for i, q in enumerate(req.get("videos", [])):
        sheet(f"v{i}", [(next(v["thumbnail"] for v in h["videos"].values() if v.get("thumbnail")), f"{h['id']} {h['duration']}s {h['videos']['medium']['width']}x{h['videos']['medium']['height']} {h['tags'][:20]}") for h in pix("videos/", q=q, per_page=15)])
    for i, q in enumerate(req.get("photos", [])):
        sheet(f"p{i}", [(h["webformatURL"], f"{h['id']} {h['imageWidth']}x{h['imageHeight']}") for h in pix("", q=q, per_page=15, image_type="photo")])
    for i, q in enumerate(req.get("commons", [])):
        r = commons(generator="search", gsrsearch=q + " filetype:bitmap", gsrnamespace=6, gsrlimit=15, iiurlwidth=330)
        sheet(f"c{i}", [(p["imageinfo"][0]["thumburl"], f"{i}.{k} {p['imageinfo'][0]['width']}x{p['imageinfo'][0]['height']}") for k, p in enumerate(r)])
        for k, p in enumerate(r):
            m = p["imageinfo"][0]["extmetadata"]
            print(f"{i}.{k}", p["title"], m.get("LicenseShortName", {}).get("value"), re.sub("<.*?>", "", m.get("Artist", {}).get("value", "")).strip()[:50])
    for i in req.get("fetch", []):
        v = pix("videos/", id=i)[0]["videos"].values(); v = min((x for x in v if x.get("url") and x.get("height")), key=lambda x: abs(x["height"] - 1920))
        src = OUT / "d.tmp"; src.write_bytes(get(v["url"]).content)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-t", "14", "-an", "-vf", "scale=-2:1920,fps=30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(OUT / f"{i}.mp4")], check=True); src.unlink()
    for i in req.get("fetch_photos", []):
        (OUT / f"{i}.jpg").write_bytes(get(pix("", id=i)[0]["largeImageURL"]).content)
    for n, t in req.get("fetch_commons", {}).items():
        f = commons(titles=t, iiurlwidth=2560)[0]["imageinfo"][0]
        (OUT / f"{n}.jpg").write_bytes(get(f.get("thumburl") or f["url"], headers=UA).content)


main()
