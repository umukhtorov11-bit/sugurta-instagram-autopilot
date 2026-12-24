"""Downloads the two chosen Wikimedia Commons photos."""
import time
import urllib.request
from pathlib import Path

B = "https://upload.wikimedia.org/wikipedia/commons/"
OUT = Path("photo/out")
OUT.mkdir(parents=True, exist_ok=True)
for name, path in (("p30", "4/4a/Argentine_-_Portugal_-_Cristiano_Ronaldo.jpg"),
                   ("p42", "c/c4/Control_de_Cristiano_Ronaldo_%285593113173%29.jpg")):
    for k in range(5):
        try:
            req = urllib.request.Request(B + path, headers={"User-Agent": "media-research/1.0"})
            (OUT / f"{name}.jpg").write_bytes(urllib.request.urlopen(req, timeout=60).read())
            break
        except Exception as e:
            print(e)
            time.sleep(4 + 6 * k)
