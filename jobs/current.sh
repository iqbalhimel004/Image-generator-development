# JOB 11 (full output): [B] probe Gemini with the NEW key only (no deploy). A untouched.
set -u
export MODAL_PROFILE=account-b
echo "=== quick probe of the fixed model names ==="
cat > /tmp/gemini_probe2.py <<'PY'
import modal, os, json, urllib.request, urllib.error
app = modal.App("gemini-probe2")
@app.function(secrets=[modal.Secret.from_name("gemini-api-key")], timeout=60)
def probe():
    key = os.environ.get("GEMINI_API_KEY",""); print("key len", len(key), "prefix", key[:4])
    for model in ["gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-flash-latest"]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        body = json.dumps({"contents":[{"role":"user","parts":[{"text":"Translate to English only: আমি ভাত খাই"}]}]}).encode()
        req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type":"application/json","x-goog-api-key":key})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read()); print(model, "OK ->", d["candidates"][0]["content"]["parts"][0]["text"].strip()[:80])
        except urllib.error.HTTPError as e:
            print(model, "HTTP", e.code, e.read()[:300])
        except Exception as e:
            print(model, "ERR", repr(e))
PY
modal run /tmp/gemini_probe2.py 2>&1 | tail -40
