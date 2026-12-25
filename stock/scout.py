"""Temporary: find free film scenes and clips for the Reel redesign (search, sheet, cut)."""
import io, json, os, re, subprocess, time
from pathlib import Path
import requests
from PIL import Image, ImageDraw

HERE = Path(__file__).parent; OUT = HERE / "out"; OUT.mkdir(exist_ok=True)
S = requests.Session(); S.headers["User-Agent"] = "SugurtaOlamiAutopilot/1.0 (Instagram content bot; contact via GitHub repo)"
strip = lambda x: re.sub("<[^>]+>", "", str(x or "")).strip()

def get(url, **p):
    for _ in range(5):
        r = S.get(url, params=p or None, timeout=90)
        if r.status_code != 429: break
        time.sleep(int(r.headers.get("retry-after", 10)) + 1)
    r.raise_for_status(); return r

def commons(q):
    pages = (get("https://commons.wikimedia.org/w/api.php", action="query", format="json", generator="search",
        gsrsearch=q + " filetype:video", gsrnamespace=6, gsrlimit=12, prop="imageinfo",
        iiprop="url|size|extmetadata").json().get("query") or {}).get("pages", {}).values()
    for p in sorted(pages, key=lambda p: p["index"]):
        i = p["imageinfo"][0]; m = i.get("extmetadata") or {}
        yield dict(title=p["title"], lic=strip((m.get("LicenseShortName") or {}).get("value")), w=i["width"], h=i["height"],
                   secs=i.get("duration"), mb=round(i["size"] / 1e6), url=i["url"], page=i["descriptionurl"])

def archive(q):
    docs = get("https://archive.org/advancedsearch.php", q=q + " AND mediatype:movies", output="json", rows=8,
               **{"fl[]": "identifier", "sort[]": "downloads desc"}).json()["response"]["docs"]
    for d in docs:
        m = get("https://archive.org/metadata/" + d["identifier"]).json(); md = m.get("metadata", {})
        vids = [f for f in m.get("files", []) if f["name"].lower().endswith((".mp4", ".mkv", ".mpeg", ".avi"))]
        yield dict(id=d["identifier"], title=md.get("title"), year=md.get("year") or md.get("date"), lic=md.get("licenseurl"),
                   rights=strip(md.get("rights"))[:200], desc=strip(md.get("description"))[:200],
                   files=[(f["name"], f.get("width"), f.get("height"), f.get("length"), round(int(f.get("size", 0)) / 1e6)) for f in vids][:6])

def ff(*a):
    import imageio_ffmpeg
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-v", "error", *a], check=True, timeout=200)

def film(url):
    """Downloads a film once (one connection, resumes after a break); the workflow caches the folder."""
    d = Path.home() / "films"; d.mkdir(exist_ok=True)
    f = d / re.sub(r"\W", "_", url)[-60:]; done = Path(str(f) + ".ok")
    for k in range(12):
        if done.exists(): break
        have = f.stat().st_size if f.exists() else 0
        with S.get(url, stream=True, timeout=60, headers={"Range": f"bytes={have}-"}) as r:
            if r.status_code == 429:
                time.sleep(int(r.headers.get("retry-after", 20)) + 1); continue
            r.raise_for_status()
            total = have + int(r.headers["content-length"])
            try:
                with open(f, "ab") as fh:
                    for c in r.iter_content(1 << 20): fh.write(c)
            except requests.RequestException as e: print("break", e, flush=True)
        print(k, f.stat().st_size, "of", total, flush=True)
        if f.stat().st_size >= total: done.touch()
    return str(f)

def main():
    req = json.loads((HERE / "request.json").read_text())
    if req["mode"] == "search":
        res = []
        for src, q in req["queries"]:
            try: res.append([src, q, list({"commons": commons, "archive": archive}[src](q))])
            except Exception as e: res.append([src, q, repr(e)[:300]])
        (OUT / f"{req['tag']}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    elif req["mode"] == "sheet":  # one small frame every N seconds, to choose scenes
        for name, url, step, start, length in req["films"]:
            ff("-skip_frame", "nokey", "-ss", str(start), "-t", str(length), "-i", film(url), "-an", "-vf",
               f"fps=1/{step},scale=200:-2:out_range=pc,format=yuvj420p,tile=10x10", "-q:v", "5", str(OUT / f"{name}_%02d.jpg"))
    else:  # cut: chosen scenes, without sound
        for name, url, a, secs in req["cuts"]:
            ff("-ss", str(a), "-i", film(url), "-t", str(secs), "-an", "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", str(OUT / f"{name}.mp4"))

main()
