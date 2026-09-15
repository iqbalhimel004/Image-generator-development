# JOB 08: [B] read translator logs (why Gemini fell back) + test Gemini key directly. Read-only.
set -u
export MODAL_PROFILE=account-b
echo "=== app logs (last 40s of stream, filtered) ==="
timeout 45 modal app logs juggernaut-ragnarok-web 2>&1 | grep -iE "TRANSLATE|gemini|translator|Traceback|Error" | tail -40 || true

echo "=== direct Gemini API test from a Modal function (uses the secret) ==="
cat > /tmp/gemini_probe.py <<'EOF'
import modal, os, json, urllib.request, urllib.error
app = modal.App("gemini-probe")
@app.function(secrets=[modal.Secret.from_name("gemini-api-key")], timeout=60)
def probe():
    key = os.environ.get("GEMINI_API_KEY", "")
    print("key present:", bool(key), "len:", len(key), "prefix:", key[:4])
    for model in ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        body = json.dumps({"contents":[{"role":"user","parts":[{"text":"Translate to English: আমি ভাত খাই"}]}]}).encode()
        req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type":"application/json","x-goog-api-key":key})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read())
                print(model, "OK ->", d["candidates"][0]["content"]["parts"][0]["text"][:120])
        except urllib.error.HTTPError as e:
            print(model, "HTTP", e.code, e.read()[:400])
        except Exception as e:
            print(model, "ERR", repr(e))
    # list models available to this key
    try:
        req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models", headers={"x-goog-api-key":key})
        with urllib.request.urlopen(req, timeout=20) as r:
            names = [m["name"] for m in json.loads(r.read()).get("models",[]) if "flash" in m["name"]]
            print("flash models:", names[:15])
    except Exception as e:
        print("list models ERR", repr(e))
EOF
modal run /tmp/gemini_probe.py 2>&1 | tail -30
