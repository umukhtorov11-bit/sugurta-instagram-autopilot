"""Uzbek voice-over with ElevenLabs (reads voice/request.json, writes voice/out/).

mode "sample": the same short text read by a few Uzbek library voices, to pick one.
mode "credits": only reports the plan and how many characters are left (needs the key's user_read permission).
mode "full":   every line of voice/script.json as its own file, read by "voice_id".
Uses Eleven v4 through the Text to Dialogue API and falls back to v3 if v4 is refused.
"""
import json
import os
import re
import sys

import requests

from .config import ROOT

API = "https://api.elevenlabs.io/v1"
VOICE_DIR = ROOT / "voice"
OUT = VOICE_DIR / "out"
FALLBACK_MODEL = "eleven_v3"


class ApiError(RuntimeError):
    def __init__(self, status, detail):
        super().__init__(f"ElevenLabs HTTP {status}: {detail}")
        self.status = status


def _call(method, path, **kw):
    r = requests.request(method, API + path, timeout=180,
                         headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}, **kw)
    if r.status_code >= 400:
        raise ApiError(r.status_code, r.text[:400])
    return r


def find_voices(names, limit=3):
    """Uzbek library voices: the named ones first, then other male Uzbek voices up to the limit."""
    found = _call("GET", "/shared-voices", params={"language": "uz", "page_size": 100}).json()["voices"]
    picked = []
    for name in names:
        match = next((v for v in found if name.lower() in v["name"].lower() and v not in picked), None)
        if match:
            picked.append(match)
        else:
            print(f"Voice not in the Uzbek library list: {name}")
    picked += [v for v in found if v.get("gender") == "male" and v not in picked]
    return picked[:limit]


def speak(text, voice_id, model, stability, language):
    body = {"inputs": [{"text": text, "voice_id": voice_id}], "language_code": language,
            "settings": {"stability": stability}}
    for m in dict.fromkeys([model, FALLBACK_MODEL]):
        try:
            return _call("POST", "/text-to-dialogue", json={**body, "model_id": m}).content, m
        except ApiError as e:
            # Only a rejected request can be helped by another model; a bad key or empty quota cannot.
            if e.status not in (400, 404, 422) or m == FALLBACK_MODEL:
                raise
            print(f"{m} refused, trying {FALLBACK_MODEL}: {e}")


def speak_library_voice(voice, text, *opts):
    """Library voices may have to be added to the account before the API can use them."""
    try:
        return speak(text, voice["voice_id"], *opts)
    except ApiError as e:
        if e.status not in (400, 404, 422):
            raise
        voice["voice_id"] = _call("POST", f"/voices/add/{voice['public_owner_id']}/{voice['voice_id']}",
                                  json={"new_name": voice["name"]}).json()["voice_id"]
        return speak(text, voice["voice_id"], *opts)


def credits_left():
    """Plan and remaining characters, or the reason they cannot be read."""
    try:
        s = _call("GET", "/user/subscription").json()
    except ApiError as e:
        return {"error": str(e)}
    keep = ("tier", "status", "character_count", "character_limit", "next_character_count_reset_unix")
    return {k: s.get(k) for k in keep}


def main():
    if not os.getenv("ELEVENLABS_API_KEY"):
        print("::warning::The ELEVENLABS_API_KEY secret is missing, so no voice was made")
        return 0
    req = json.loads((VOICE_DIR / "request.json").read_text(encoding="utf-8"))
    if req["mode"] == "credits":
        print(json.dumps(credits_left()))
        return 0
    script = json.loads((VOICE_DIR / "script.json").read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    report, failed = [], 0
    opts = (req["model"], req["stability"], script["language"])
    if req["mode"] == "sample":
        for v in find_voices(req["voices"]):
            entry = {"name": v["name"], "voice_id": v["voice_id"], "free_users_allowed": v.get("free_users_allowed")}
            try:
                audio, entry["model"] = speak_library_voice(v, req["sample_text"], *opts)
                entry["voice_id"] = v["voice_id"]
                entry["file"] = "sample_" + re.sub(r"[^a-z0-9]+", "_", v["name"].lower()).strip("_") + ".mp3"
                (OUT / entry["file"]).write_bytes(audio)
            except ApiError as e:
                entry["error"], failed = str(e), failed + 1
            report.append(entry)
    elif req["mode"] == "full":
        if not req["voice_id"]:
            sys.exit("voice_id is empty: choose a voice from the samples first")
        for line in script["lines"]:
            name = f"line_{line['id']}.mp3"
            if (OUT / name).exists():  # delete a file to have its line read again
                continue
            audio, model = speak(line["text"], req["voice_id"], *opts)
            (OUT / name).write_bytes(audio)
            report.append({"file": name, "model": model})
    else:
        sys.exit(f"Unknown mode: {req['mode']}")
    (OUT / f"{req['mode']}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 1 if report and failed == len(report) else 0


if __name__ == "__main__":
    sys.exit(main())
