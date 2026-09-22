
import modal

APP_NAME = "juggernaut-ragnarok-web"

UI_USER = "iqbal"
UI_PASSWORD = "414144635h"

app = modal.App(APP_NAME)

# Idle windows: how long a warm container is kept after the last request.
# Longer = fewer cold starts (GPU cold start ≈ 30–60 s with snapshot restore),
# at the price of idle billing (L4 ≈ $0.13 per 10 idle minutes).
GPU_SCALEDOWN_SECONDS = 300
WEB_SCALEDOWN_SECONDS = 300
model_volume = modal.Volume.from_name("juggernaut-models")

# Small config Volume (account-local) holding the hashed portal password.
# The plaintext password is never stored anywhere once it has been changed
# from the UI; UI_PASSWORD above is only the fallback while no file exists.
config_volume = modal.Volume.from_name("aperture-config", create_if_missing=True)
AUTH_CONFIG_PATH = "/config/auth.json"
# PBKDF2-SHA256 hash of the admin secret required to change the password
# (the secret itself is not in the code).
ADMIN_SECRET_HASH = "pbkdf2_sha256$200000$Wueo4CI1SdLRYUlx16QfVw==$vHM6942jfDavev+tcEIZCVzRGZ2FABkV1rzUfDuCvj8="

# Public hostnames that front this app through a reverse proxy (Cloudflare
# Worker). Modal's ingress replaces X-Forwarded-Host with the .modal.run host,
# so the proxy sends the public host in X-Aperture-Host and the auth middleware
# restores it (allow-listed only) for Gradio, which builds file URLs from it.
PUBLIC_PROXY_HOSTS = ("image.iqbalsir.tech",)

# SDXL-family checkpoints available in the UI "Model" dropdown.
# All paths live on the juggernaut-models Volume (mounted at /models).
DEFAULT_MODEL_NAME = "Juggernaut XL Ragnarok"
MODEL_REGISTRY = {
    "Juggernaut XL Ragnarok": "/models/juggernautXL_ragnarokBy.safetensors",
    "RealVisXL V5.0": "/models/checkpoints/RealVisXL_V5.0_fp16.safetensors",
    "CyberRealistic XL v10": "/models/checkpoints/CyberRealisticXLPlay_V10.0_FP16.safetensors",
}

# Optional extra checkpoints registered at runtime (no code deploy needed).
# JSON on the aperture-config Volume:
#   {"version": 1, "models": [{"name": "...", "path": "/models/...", "status": "active"}]}
# Only entries with status "active" are offered; built-ins above always stay.
MODEL_REGISTRY_PATH = "/config/models.json"


def load_model_registry(reload_volume=False):
    """Built-in checkpoints plus 'active' entries from MODEL_REGISTRY_PATH.

    Any problem with the file (missing, unreadable, malformed) falls back to
    the built-ins only, so generation never breaks because of the registry."""
    import json
    import os

    registry = dict(MODEL_REGISTRY)
    if reload_volume:
        try:
            config_volume.reload()
        except Exception as error:  # noqa: BLE001
            print(f"APERTURE_MODELS volume reload skipped: {error!r}", flush=True)
    if not os.path.isfile(MODEL_REGISTRY_PATH):
        return registry
    # Validate the whole file first; merge only if every entry is well-formed,
    # so a malformed file can never contribute a partial set of models.
    extra = {}
    try:
        with open(MODEL_REGISTRY_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            raise ValueError("registry root must be an object with a 'models' list")
        for entry in data["models"]:
            if not isinstance(entry, dict):
                raise ValueError(f"model entry is not an object: {entry!r}")
            name, path, status = entry.get("name"), entry.get("path"), entry.get("status")
            if not isinstance(name, str) or not isinstance(path, str) or not isinstance(status, str):
                raise ValueError(f"name/path/status must be strings: {entry!r}")
            name, path = name.strip(), path.strip()
            if not name or not path:
                raise ValueError(f"empty name or path: {entry!r}")
            # LoRA entries share this file but are never offered as checkpoints.
            if status == "active" and name not in registry and entry.get("kind", "checkpoint") != "lora":
                extra[name] = path
    except Exception as error:  # noqa: BLE001
        print(f"APERTURE_MODELS registry unreadable, using built-ins: {error!r}", flush=True)
        return registry
    registry.update(extra)
    return registry


def load_lora_registry(reload_volume=False):
    """{display name: path} for registry entries with kind == "lora" and status
    "active". Reads the same file as load_model_registry but is lenient: entries
    that are not well-formed LoRA records are skipped rather than failing the
    whole file (the GPU side re-validates the path against LORA_DIR anyway).
    An unreadable/malformed file → no LoRAs; generation itself is unaffected."""
    import json
    import os

    if reload_volume:
        try:
            config_volume.reload()
        except Exception as error:  # noqa: BLE001
            print(f"APERTURE_MODELS volume reload skipped: {error!r}", flush=True)
    loras = {}
    if not os.path.isfile(MODEL_REGISTRY_PATH):
        return loras
    try:
        with open(MODEL_REGISTRY_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            raise ValueError("registry root must be an object with a 'models' list")
        for entry in data["models"]:
            if not isinstance(entry, dict) or entry.get("kind") != "lora":
                continue
            name, path, status = entry.get("name"), entry.get("path"), entry.get("status")
            if isinstance(name, str) and isinstance(path, str) and status == "active" and name.strip() and path.strip():
                loras[name.strip()] = path.strip()
    except Exception as error:  # noqa: BLE001
        print(f"APERTURE_MODELS lora registry unreadable, offering none: {error!r}", flush=True)
        return {}
    return loras


def registry_default_model(reload_volume=False):
    """Name of the model the UI should pre-select: the registry's "default"
    entry when it names a currently offered model, else DEFAULT_MODEL_NAME."""
    import json

    registry = load_model_registry(reload_volume=reload_volume)
    try:
        with open(MODEL_REGISTRY_PATH, "r", encoding="utf-8") as fh:
            default = json.load(fh).get("default")
        if isinstance(default, str) and default in registry:
            return default
    except Exception:  # noqa: BLE001  (missing/malformed file → built-in default)
        pass
    return DEFAULT_MODEL_NAME


# ============================================================
# BUILD: NMKD UPSCALER
# ============================================================

def download_nmkd():
    from huggingface_hub import hf_hub_download

    hf_hub_download(
        repo_id="gemasai/4x_NMKD-Siax_200k",
        filename="4x_NMKD-Siax_200k.pth",
        local_dir="/opt/upscalers",
    )


# ============================================================
# GPU IMAGE
# ============================================================

gpu_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install(
        "libgl1",
        "libglib2.0-0",
    )
    .pip_install(
        "torch==2.8.0",
        "torchvision==0.23.0",
        "diffusers==0.35.1",
        "transformers==4.56.0",
        "tokenizers==0.22.0",
        "huggingface-hub==0.36.0",
        "accelerate==1.10.1",
        "peft==0.17.1",  # required by diffusers' load_lora_weights (PEFT backend)
        "safetensors",
        "ultralytics==8.4.146",
        "spandrel==0.4.2",
        "Pillow",
        "numpy",
        "lark==1.3.1",
        "https://github.com/xhinker/sd_embed/archive/4a47f71150a22942fa606fb741a1c971d95ba56f.zip",
    )
    .run_function(download_nmkd)
)



# ============================================================
# BENGALI -> ENGLISH TRANSLATOR
# ============================================================

def _download_bn_en_translator():

    from huggingface_hub import snapshot_download

    snapshot_download(
        repo_id="Helsinki-NLP/opus-mt-bn-en",
        local_dir="/opt/bn-en-translator",
    )


translator_image = (
    modal.Image.debian_slim(
        python_version="3.12"
    )

    # CPU-only PyTorch:
    # no CUDA packages are needed for translation.
    .pip_install(
        "torch==2.8.0",
        index_url=(
            "https://download.pytorch.org/whl/cpu"
        ),
    )

    .pip_install(
        "transformers==4.56.0",
        "huggingface-hub==0.36.0",
        "sentencepiece==0.2.1",
        "sacremoses==0.1.1",
    )

    # Bake the translator into the Modal Image.
    # It will not download again on every request.
    .run_function(
        _download_bn_en_translator
    )
)


class GeminiCore:
    """Gemini translation/prompt-enhancement logic shared by the remote
    BengaliTranslator container and the web container (called directly there
    to skip a container hop). Pure Python + stdlib HTTPS; no Modal objects."""

    def __init__(self, api_key=None, model=None):
        if api_key is not None:
            self.gemini_key = (api_key or "").strip()
        if model is not None:
            self.gemini_model = (model or "gemini-3.6-flash").strip()
        self.gemini_model_used = None

    GEMINI_TIMEOUT_SECONDS = 12

    # Tried in order; a model that is retired/404s is skipped automatically.
    GEMINI_FALLBACK_MODELS = (
        "gemini-3.5-flash-lite",
        "gemini-flash-latest",
    )

    GEMINI_INSTRUCTIONS = (
        "You prepare prompts for a Stable Diffusion XL (Juggernaut) image "
        "generator. The input is a JSON object with the fields prompt, "
        "negative_prompt, face_prompt and hand_prompt. Any field may be "
        "empty, Bengali, English or mixed.\n"
        "Rules:\n"
        "1. prompt: first translate the Bengali faithfully into natural "
        "English, then rewrite it as a high-quality SDXL prompt. Keep EVERY "
        "subject, number of people, action, clothing, object, place, time of "
        "day, mood and style the user asked for. Never add new subjects, "
        "never remove or change the user's intent. Add only concise "
        "photographic detail: lighting, camera or lens, skin/fabric texture, "
        "composition, and quality words such as 'photorealistic, highly "
        "detailed, sharp focus, 8k'. Use comma-separated phrases, 40-90 "
        "words. If the user clearly asks for a non-photographic style "
        "(cartoon, anime, oil painting, sketch...), keep that style and do "
        "not force photorealism.\n"
        "2. negative_prompt, face_prompt, hand_prompt: faithful translation "
        "only, comma-separated, no additions, no enhancement.\n"
        "3. Text that is already English must stay exactly unchanged. In "
        "mixed text translate only the Bengali parts.\n"
        "4. Use standard English spellings for Bengali names and places "
        "(e.g. Dhaka, Sundarbans, Cox's Bazar, Padma river).\n"
        "5. Empty input fields stay empty.\n"
        "6. Output ONLY a JSON object with exactly these keys: prompt, "
        "negative_prompt, face_prompt, hand_prompt. No markdown, no notes."
    )


    def _has_bengali(self, text):

        if not text:
            return False

        return any(
            "ঀ" <= ch <= "৿"
            for ch in text
        )


    def _gemini_request(self, payload, model, style_hint=""):
        """Single HTTPS call to Gemini generateContent (stdlib only)."""

        import json
        import urllib.request

        user_text = json.dumps(payload, ensure_ascii=False)
        if style_hint:
            user_text += (
                "\n\nAdditional instruction for the prompt field: "
                + str(style_hint)
            )

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent"
        )

        import urllib.error

        def _body(disable_thinking):
            generation_config = {
                "temperature": 0.3,
                "maxOutputTokens": 1024,
                "responseMimeType": "application/json",
            }
            if disable_thinking:
                # Gemini 2.5/3.x "flash" models think before answering; for a
                # short translation that costs 20-60 s. Turn it off.
                generation_config["thinkingConfig"] = {"thinkingBudget": 0}
            return json.dumps(
                {
                    "system_instruction": {
                        "parts": [{"text": self.GEMINI_INSTRUCTIONS}]
                    },
                    "contents": [
                        {
                            "role": "user",
                            "parts": [{"text": user_text}],
                        }
                    ],
                    "generationConfig": generation_config,
                }
            ).encode("utf-8")

        def _call(disable_thinking):
            request = urllib.request.Request(
                url,
                data=_body(disable_thinking),
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self.gemini_key,
                },
            )
            with urllib.request.urlopen(
                request,
                timeout=self.GEMINI_TIMEOUT_SECONDS,
            ) as response:
                return json.loads(response.read().decode("utf-8"))

        try:
            data = _call(True)
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                detail = error.read().decode("utf-8", "replace")[:300]
            except Exception:  # noqa: BLE001
                pass
            if error.code == 400 and "think" in detail.lower():
                # Model does not accept thinkingConfig -> plain request.
                data = _call(False)
            else:
                raise RuntimeError(f"HTTP {error.code}: {detail}") from error

        text = (
            data["candidates"][0]["content"]["parts"][0]["text"]
        )

        # Be tolerant of accidental ```json fences.
        text = text.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]

        return json.loads(text)


    def _translate_with_gemini(self, fields, style_hint=""):
        """Returns dict of 4 fields or raises."""

        import time

        payload = {
            key: (value or "").strip()
            for key, value in fields.items()
        }

        last_error = None

        candidates = [self.gemini_model] + [
            m for m in self.GEMINI_FALLBACK_MODELS
            if m != self.gemini_model
        ]

        result = None

        for index, model in enumerate(candidates):
            try:
                result = self._gemini_request(payload, model, style_hint)
                self.gemini_model_used = model
                # Try the model that works first next time (skips a failing
                # primary model instead of paying for it on every call).
                self.gemini_model = model
                break
            except Exception as error:  # noqa: BLE001
                last_error = error
                print(
                    "JUGGERNAUT_TRANSLATE gemini model "
                    f"{model} failed: {error!r}",
                    flush=True,
                )
                if index < len(candidates) - 1:
                    time.sleep(0.5)

        if result is None:
            raise RuntimeError(
                f"gemini failed for all models {candidates}: "
                f"{last_error!r}"
            )

        if not isinstance(result, dict):
            raise ValueError("gemini returned non-object JSON")

        cleaned = {}

        for key, original in payload.items():

            # Guard rails: English-only or empty inputs are never altered,
            # whatever the model returned.
            if not original or not self._has_bengali(original):
                cleaned[key] = original
                continue

            value = result.get(key)

            if not isinstance(value, str) or not value.strip():
                raise ValueError(
                    f"gemini returned empty/invalid value for {key}"
                )

            value = " ".join(value.split())

            # Leftover Bengali means the translation is incomplete.
            if self._has_bengali(value):
                raise ValueError(
                    f"gemini left Bengali text in {key}"
                )

            cleaned[key] = value

        return cleaned



@app.cls(
    image=translator_image,
    cpu=2.0,
    memory=3072,
    min_containers=0,
    max_containers=1,
    scaledown_window=60,
    timeout=180,
    secrets=[
        modal.Secret.from_name("gemini-api-key"),
    ],
)
class BengaliTranslator(GeminiCore):
    """Bengali -> English translator.

    Primary engine: Google Gemini (translation + photorealistic prompt
    enhancement for the main prompt; faithful translation for the other
    fields). Fallback engine: the original local opus-mt-bn-en model, used
    automatically whenever Gemini is unavailable, so behaviour never gets
    worse than before.
    """

    @modal.enter()
    def load(self):

        import os

        # ---- fallback engine (opus-mt) is loaded lazily on first use ----
        # Loading transformers + the model costs ~15-20 s of cold start;
        # with Gemini as the primary engine it is rarely needed.
        self.tokenizer = None
        self.model = None

        # ---- primary engine ----
        self.gemini_key = (
            os.environ.get("GEMINI_API_KEY", "").strip()
        )
        self.gemini_model = (
            os.environ.get("GEMINI_MODEL", "gemini-3.6-flash").strip()
        )

        print(
            "Bengali -> English translator ready. "
            f"gemini={'on' if self.gemini_key else 'OFF (no key)'} "
            f"model={self.gemini_model}",
            flush=True,
        )

    # --------------------------------------------------------
    # helpers
    # --------------------------------------------------------

    def _ensure_fallback_model(self):
        """Load the original opus-mt model on demand (idempotent)."""

        if self.model is not None:
            return

        import time

        started = time.monotonic()

        from transformers import (
            AutoTokenizer,
            AutoModelForSeq2SeqLM,
        )

        model_dir = "/opt/bn-en-translator"

        self.tokenizer = AutoTokenizer.from_pretrained(
            model_dir,
            local_files_only=True,
        )
        self.model = AutoModelForSeq2SeqLM.from_pretrained(
            model_dir,
            local_files_only=True,
        )
        self.model.eval()

        print(
            "JUGGERNAUT_TRANSLATE opus-mt fallback loaded in "
            f"{time.monotonic() - started:.1f}s",
            flush=True,
        )

    def _translate_one(self, text):
        """Original opus-mt translation (fallback)."""

        import torch

        if not text:
            return ""

        self._ensure_fallback_model()

        text = text.strip()

        # English-only text is preserved exactly.
        if not self._has_bengali(text):
            return text

        encoded = self.tokenizer(
            text,
            return_tensors="pt",
            truncation=True,
            max_length=512,
        )

        with torch.inference_mode():
            generated = self.model.generate(
                **encoded,
                num_beams=4,
                do_sample=False,
                max_new_tokens=256,
                early_stopping=True,
            )

        result = self.tokenizer.decode(
            generated[0],
            skip_special_tokens=True,
        )

        return result.strip()

    # --------------------------------------------------------
    # public API (signature unchanged)
    # --------------------------------------------------------

    @modal.method()
    def translate_fields(
        self,
        prompt,
        negative_prompt,
        face_prompt,
        hand_prompt,
        style_hint="",
    ):

        import time

        fields = {
            "prompt": prompt or "",
            "negative_prompt": negative_prompt or "",
            "face_prompt": face_prompt or "",
            "hand_prompt": hand_prompt or "",
        }

        # Nothing Bengali anywhere -> identical to previous behaviour.
        if not any(self._has_bengali(v) for v in fields.values()):
            return (
                fields["prompt"].strip(),
                fields["negative_prompt"].strip(),
                fields["face_prompt"].strip(),
                fields["hand_prompt"].strip(),
                "none (already English)",
            )

        if self.gemini_key:
            started = time.monotonic()
            try:
                result = self._translate_with_gemini(fields, style_hint)
                print(
                    "JUGGERNAUT_TRANSLATE engine=gemini "
                    f"model={getattr(self, 'gemini_model_used', self.gemini_model)} "
                    f"seconds={time.monotonic() - started:.2f}",
                    flush=True,
                )
                return (
                    result["prompt"],
                    result["negative_prompt"],
                    result["face_prompt"],
                    result["hand_prompt"],
                    f"Gemini ({getattr(self, 'gemini_model_used', self.gemini_model)})",
                )
            except Exception as error:  # noqa: BLE001
                print(
                    "JUGGERNAUT_TRANSLATE engine=gemini FAILED -> "
                    f"falling back to opus-mt: {error!r}",
                    flush=True,
                )
        else:
            print(
                "JUGGERNAUT_TRANSLATE engine=opus-mt (no GEMINI_API_KEY)",
                flush=True,
            )

        # ---- fallback: original behaviour ----
        return (
            self._translate_one(fields["prompt"]),
            self._translate_one(fields["negative_prompt"]),
            self._translate_one(fields["face_prompt"]),
            self._translate_one(fields["hand_prompt"]),
            "opus-mt fallback (Gemini unavailable)",
        )


# ============================================================
# WEB IMAGE
# ============================================================

web_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(
        "gradio==5.49.1",
        "Pillow",
    )
)


# ============================================================
# MODEL MANAGER: DOWNLOAD + VERIFY + STAGE (admin only, CPU)
# ============================================================
#
# New checkpoints are downloaded into a staging folder on the models Volume,
# verified (size, safetensors header, SDXL key signature) and recorded in
# /config/models.json with status "staged". Nothing becomes selectable in the
# UI until a later admin step activates it, and existing files are never
# overwritten, so a bad download cannot affect generation.

MODEL_STAGING_DIR = "/models/checkpoints/staging"
CIVITAI_KEY_PATH = "/config/civitai_api_key"
MODEL_DOWNLOAD_HOSTS = ("huggingface.co", "civitai.com", "www.civitai.com")
MODEL_MIN_BYTES = 1_000_000_000   # SDXL fp16 checkpoints are ~6.5 GB; below 1 GB is not one
MODEL_MAX_BYTES = 15_000_000_000
MODEL_REGISTRY_BACKUPS = 5


class RegistryStateUncertain(Exception):
    """Raised by write_model_registry_file when the Volume commit failed AND the
    local undo also failed: this container's models.json may now differ from the
    durable copy. Callers must tell the admin explicitly and must not claim any
    particular state; the admin should run Rollback or re-check the list."""


def _model_slug(name):
    import re
    slug = re.sub(r"[^A-Za-z0-9]+", "_", str(name or "")).strip("_")
    return slug[:80]


def read_model_registry_file():
    """Raw registry dict (all statuses) or an empty v1 skeleton. Never raises."""
    import json
    import os

    try:
        if os.path.isfile(MODEL_REGISTRY_PATH):
            with open(MODEL_REGISTRY_PATH, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("models"), list):
                return data
            print("APERTURE_MODELS registry file has wrong shape; starting fresh", flush=True)
    except Exception as error:  # noqa: BLE001
        print(f"APERTURE_MODELS registry file unreadable; starting fresh: {error!r}", flush=True)
    return {"version": 1, "models": []}


def write_model_registry_file(data):
    """Back up the current registry, then write `data` atomically and commit."""
    import glob
    import json
    import os
    import shutil
    import time

    os.makedirs(os.path.dirname(MODEL_REGISTRY_PATH), exist_ok=True)
    backup = None
    if os.path.isfile(MODEL_REGISTRY_PATH):
        now = time.time()
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(now)) + f"-{int((now % 1) * 1_000_000):06d}"
        backup = f"{MODEL_REGISTRY_PATH}.bak-{stamp}"
        shutil.copyfile(MODEL_REGISTRY_PATH, backup)
        backups = sorted(glob.glob(f"{MODEL_REGISTRY_PATH}.bak-*"))
        for old in backups[:-MODEL_REGISTRY_BACKUPS]:
            os.remove(old)
    tmp = MODEL_REGISTRY_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, MODEL_REGISTRY_PATH)
    try:
        config_volume.commit()
    except Exception as commit_error:
        # Keep this container's view identical to the durable one: undo the
        # local replace so a failed commit can never expose an uncommitted state
        # (e.g. an "active" entry the caller then reports as not saved).
        # Note (Modal docs, "Volume commits and reloads"): Volumes ALSO run
        # background commits every few seconds and on container shutdown, and
        # reload() may implicitly commit. So the undo is what makes the durable
        # end state equal the previous content even if a background commit
        # already captured the new file; if the undo itself fails (see below)
        # the new file WILL become durable shortly — hence the explicit
        # RegistryStateUncertain signal instead of any claim about the state.
        try:
            if backup is not None:
                shutil.copyfile(backup, tmp)
                os.replace(tmp, MODEL_REGISTRY_PATH)
            else:
                os.remove(MODEL_REGISTRY_PATH)
        except Exception as undo_error:  # noqa: BLE001
            print(f"APERTURE_MODELS registry local undo failed: {undo_error!r}", flush=True)
            raise RegistryStateUncertain(
                f"commit failed ({commit_error}) and the local undo also failed ({undo_error})"
            ) from commit_error
        raise


def _validate_download_url(url):
    """Return (normalised_url, host) or raise ValueError."""
    from urllib.parse import urlparse

    url = str(url or "").strip()
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in MODEL_DOWNLOAD_HOSTS:
        raise ValueError(
            "URL must be an https link on huggingface.co or civitai.com"
        )
    if host == "huggingface.co" and "/blob/" in parsed.path:
        url = url.replace("/blob/", "/resolve/", 1)
    return url, host


def _inspect_safetensors_header(path):
    """Return the set of tensor names in a .safetensors file after checking that
    the file is complete: every tensor's data_offsets must lie inside the file
    and the data section must end exactly at EOF. Raises ValueError otherwise."""
    import json
    import os
    import struct

    file_size = os.path.getsize(path)
    with open(path, "rb") as fh:
        head = fh.read(8)
        if len(head) < 8:
            raise ValueError("file too small to be a safetensors checkpoint")
        (header_len,) = struct.unpack("<Q", head)
        if header_len <= 0 or header_len > 100_000_000 or 8 + header_len > file_size:
            raise ValueError("invalid safetensors header length (not a safetensors file)")
        header = json.loads(fh.read(header_len).decode("utf-8"))
    if not isinstance(header, dict):
        raise ValueError("invalid safetensors header")
    data_end = 0
    tensors = 0
    for key, meta in header.items():
        if key == "__metadata__":
            continue
        offsets = meta.get("data_offsets") if isinstance(meta, dict) else None
        if (
            not isinstance(offsets, list) or len(offsets) != 2
            or not all(isinstance(o, int) and o >= 0 for o in offsets)
            or offsets[0] > offsets[1]
        ):
            raise ValueError(f"invalid data_offsets for tensor {key!r}")
        data_end = max(data_end, offsets[1])
        tensors += 1
    if tensors == 0:
        raise ValueError("safetensors header lists no tensors")
    expected_size = 8 + header_len + data_end
    if expected_size != file_size:
        raise ValueError(
            f"file is incomplete or corrupt: header expects {expected_size} bytes, "
            f"file has {file_size}"
        )
    return set(header.keys())


class _HttpsOnlyRedirectHandler:
    """Factory for a urllib redirect handler that allows at most `limit`
    redirects and only to https URLs with a real hostname (no IP literals,
    no scheme downgrade). Defined lazily so the module imports without urllib."""

    @staticmethod
    def build(limit=5):
        import ipaddress
        import urllib.request
        from urllib.parse import urlparse

        class Handler(urllib.request.HTTPRedirectHandler):
            max_redirections = limit

            def redirect_request(self, req, fp, code, msg, headers, newurl):
                parsed = urlparse(newurl)
                host = (parsed.hostname or "").lower()
                if parsed.scheme != "https" or not host:
                    raise ValueError(f"refusing redirect to non-https URL: {newurl.split('?', 1)[0]}")
                try:
                    ipaddress.ip_address(host)
                except ValueError:
                    pass
                else:
                    raise ValueError("refusing redirect to an IP-literal host")
                if host in ("localhost",) or host.endswith((".local", ".internal")):
                    raise ValueError("refusing redirect to an internal host")
                return super().redirect_request(req, fp, code, msg, headers, newurl)

        return Handler()


def _check_sdxl_signature(keys):
    """Raise ValueError unless the tensor names look like an SDXL checkpoint."""
    has_unet = any(k.startswith("model.diffusion_model.") for k in keys)
    has_clip_g = any(
        k.startswith("conditioner.embedders.1.") or k.startswith("text_encoder_2.")
        for k in keys
    )
    if any(k.startswith("cond_stage_model.") for k in keys) and not has_clip_g:
        raise ValueError("this is a Stable Diffusion 1.x/2.x checkpoint, not SDXL")
    if not (has_unet and has_clip_g):
        raise ValueError("tensor names do not match an SDXL checkpoint")


# LoRA files (small, additive adapters loaded per request on top of the active
# checkpoint). Stored beside checkpoints on the models Volume, registered in the
# same models.json with kind="lora"; they never affect the base model.
LORA_DIR = "/models/loras"
LORA_MIN_BYTES = 1_000_000        # 1 MB
LORA_MAX_BYTES = 2_000_000_000    # 2 GB


def _check_lora_signature(keys):
    """Raise ValueError unless the tensor names look like a LoRA that diffusers
    can load: kohya/sd-scripts format (lora_unet_*, lora_te*_*) or the diffusers
    format (*.lora_A.* / *.lora_B.* / *.lora_down.* / *.lora_up.*). A full
    checkpoint is rejected explicitly. (Prefixes taken from diffusers 0.35.1
    loaders/lora_conversion_utils.py and load_lora_weights' 'lora' key check.)"""
    if any(k.startswith("model.diffusion_model.") or k.startswith("conditioner.embedders.") for k in keys):
        raise ValueError("this is a full checkpoint, not a LoRA — add it as a Checkpoint instead")
    kohya = any(k.startswith(("lora_unet_", "lora_te_", "lora_te1_", "lora_te2_")) for k in keys)
    diffusers_fmt = any((".lora_A." in k or ".lora_B." in k or ".lora_down." in k or ".lora_up." in k) for k in keys)
    if not (kohya or diffusers_fmt):
        raise ValueError("tensor names do not match a LoRA (expected lora_unet_/lora_te*_ or .lora_A/.lora_B keys)")
    if not all("lora" in k or k.endswith(".alpha") or k == "__metadata__" for k in keys):
        raise ValueError("file mixes LoRA and non-LoRA tensors; diffusers would reject it")


@app.function(
    image=web_image,
    cpu=0.5,
    memory=512,
    timeout=120,
    volumes={"/models": model_volume},
)
def remove_model_file(path, kind="checkpoint"):
    """Model Manager: delete one downloaded file from the models Volume.

    Runs in a container that MOUNTS /models — the web container does not, so a
    delete attempted there can never see the file (the registry entry vanished
    but the bytes stayed on the Volume). Containment is enforced HERE, where the
    paths actually resolve: the file must be a regular file whose real path is
    inside the real path of LORA_DIR (kind="lora") or MODEL_STAGING_DIR.
    Returns {"ok": bool, "removed": bool, "message": str}; never raises."""
    import os

    try:
        root = os.path.realpath(LORA_DIR if str(kind) == "lora" else MODEL_STAGING_DIR)
        target = os.path.realpath(str(path or ""))
        if not path:
            return {"ok": True, "removed": False, "message": "no file recorded for this entry"}
        if os.path.islink(path):
            return {"ok": False, "removed": False, "message": f"refusing to delete a symlink: {path}"}
        if os.path.commonpath([root, target]) != root or target == root:
            return {"ok": False, "removed": False, "message": f"file is outside the managed folder, kept: {path}"}
        # reload() brings the durable state into this container's view; a staged
        # file committed after this container started is invisible without it.
        reload_ok = True
        try:
            model_volume.reload()
        except Exception as error:  # noqa: BLE001
            reload_ok = False
            print(f"APERTURE_MODELS remove: volume reload FAILED: {error!r}", flush=True)
        if not os.path.isfile(target):
            if not reload_ok:
                # A stale view and a genuinely deleted file look identical here.
                # Claiming "already gone" would make delete_model drop the registry
                # entry while the file may still exist durably (an orphan nothing in
                # the UI can reach). Refuse instead; the entry is kept and a retry
                # on a container with a fresh view resolves it.
                return {
                    "ok": False,
                    "removed": False,
                    "message": (
                        "could not refresh the models Volume and the file is not "
                        "visible here, so its real state is unknown; entry kept - "
                        "please try Delete again"
                    ),
                }
            return {"ok": True, "removed": False, "message": "file was already gone"}
        os.remove(target)
        # os.remove only proves the file left THIS container's mounted view; the
        # deletion is durable once commit() succeeds. If it does not, do not guess
        # in either direction - prove the outcome. reload() republishes the durable
        # state into this container (and per Modal's docs may itself flush the
        # pending change), so what we see after it IS the durable state.
        committed = True
        commit_note = ""
        try:
            model_volume.commit()
        except Exception as commit_error:  # noqa: BLE001
            commit_note = str(commit_error)[:120]
            print(
                f"APERTURE_MODELS remove: commit failed path={target!r}: "
                f"{commit_error!r}; retrying",
                flush=True,
            )
            try:
                model_volume.commit()
            except Exception as retry_error:  # noqa: BLE001
                committed = False
                print(
                    f"APERTURE_MODELS remove: commit retry failed: {retry_error!r}; "
                    "verifying against the durable state",
                    flush=True,
                )
        if not committed:
            try:
                model_volume.reload()
            except Exception as verify_error:  # noqa: BLE001
                return {
                    "ok": False,
                    "removed": False,
                    "message": (
                        f"the file was removed locally but the deletion could not be "
                        f"confirmed (commit: {commit_note}; verify: "
                        f"{str(verify_error)[:80]}); entry kept - please try again"
                    ),
                }
            if os.path.isfile(target):
                return {
                    "ok": False,
                    "removed": False,
                    "message": (
                        f"the deletion did not persist (commit failed: {commit_note}); "
                        f"the file is still on the Volume and the entry is kept"
                    ),
                }
            print(
                f"APERTURE_MODELS removed file {target} "
                "(commit failed but the durable state confirms the deletion)",
                flush=True,
            )
            return {
                "ok": True,
                "removed": True,
                "message": f"deleted {os.path.basename(target)}",
                "note": (
                    f"the first Volume commit reported '{commit_note}', but the "
                    f"Volume was re-read afterwards and confirms the file is gone"
                ),
            }
        print(f"APERTURE_MODELS removed file {target}", flush=True)
        return {"ok": True, "removed": True, "message": f"deleted {os.path.basename(target)}"}
    except Exception as error:  # noqa: BLE001
        print(f"APERTURE_MODELS remove FAILED path={path!r}: {error!r}", flush=True)
        return {"ok": False, "removed": False, "message": f"{type(error).__name__}: {str(error)[:200]}"}


@app.function(
    image=web_image,
    cpu=1.0,
    memory=2048,
    timeout=3600,
    volumes={"/models": model_volume, "/config": config_volume},
)
def download_checkpoint(url, name, kind="checkpoint"):
    """Download → verify → register one file. kind="checkpoint": SDXL checkpoint
    to the staging dir, status "staged" (activation needs a GPU test-load).
    kind="lora": LoRA to LORA_DIR, status "active" immediately — LoRAs are
    per-request adapters and cannot break the base model; a bad one fails only
    the generation that selects it, with a clear error.
    Always returns a result dict ({"ok": bool, "message": str[, "entry": dict]});
    never raises. Never overwrites an existing file; on any failure nothing is left behind."""
    import hashlib
    import os
    import time
    import urllib.request
    from urllib.parse import urlencode, urlparse, parse_qsl, urlunparse

    started = time.monotonic()
    part_path = final_path = None
    final_present = False  # True once the file sits at final_path (committed or not)

    def fail(message):
        print(f"APERTURE_MODELS download FAILED name={name!r}: {message}", flush=True)
        return {"ok": False, "message": message}

    try:
        kind = "lora" if str(kind).strip().lower() == "lora" else "checkpoint"
        target_dir = LORA_DIR if kind == "lora" else MODEL_STAGING_DIR
        min_bytes = LORA_MIN_BYTES if kind == "lora" else MODEL_MIN_BYTES
        max_bytes = LORA_MAX_BYTES if kind == "lora" else MODEL_MAX_BYTES
        name = " ".join(str(name or "").split())
        slug = _model_slug(name)
        if not name or not slug:
            return fail("Model name is empty or has no letters/digits.")
        try:
            url, host = _validate_download_url(url)
        except ValueError as error:
            return fail(str(error))

        config_volume.reload()
        model_volume.reload()
        registry = read_model_registry_file()
        taken = {m.get("name") for m in registry["models"] if isinstance(m, dict)}
        if name in MODEL_REGISTRY or name in taken:
            return fail(f"A model named '{name}' already exists.")
        os.makedirs(target_dir, exist_ok=True)
        final_path = os.path.join(target_dir, f"{slug}.safetensors")
        part_path = final_path + ".part"
        if os.path.exists(final_path):
            return fail(f"File already exists on the Volume: {final_path}")
        # O_EXCL: a second download of the same slug cannot run concurrently.
        try:
            part_fd = os.open(part_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            # A .part has no registry entry, so nothing in the admin UI can delete
            # it. If this container is killed mid-download (OOM, preemption) the
            # cleanup below never runs and the leftover .part would block this
            # model name forever. This function's timeout is 3600 s, so a .part
            # older than twice that cannot belong to a running download: reclaim
            # it. Anything younger is treated as a live download, as before.
            reclaimed = False
            try:
                age = time.time() - os.path.getmtime(part_path)
                if age > 2 * 3600:
                    os.remove(part_path)
                    part_fd = os.open(
                        part_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644
                    )
                    reclaimed = True
                    print(
                        f"APERTURE_MODELS reclaimed abandoned {part_path} "
                        f"(age {age / 3600:.1f} h)",
                        flush=True,
                    )
            except OSError as reclaim_error:
                print(
                    f"APERTURE_MODELS could not reclaim {part_path}: {reclaim_error!r}",
                    flush=True,
                )
            if not reclaimed:
                part_path = None  # not ours; do not delete it in cleanup
                return fail("A download for this model is already in progress.")

        if host.endswith("civitai.com"):
            # Civitai wants the API key as a query parameter (it survives the
            # redirect to their storage; an Authorization header would not).
            key = ""
            try:
                with open(CIVITAI_KEY_PATH, "r", encoding="utf-8") as fh:
                    key = fh.read().strip()
            except OSError:
                pass
            if key:
                parts = urlparse(url)
                query = dict(parse_qsl(parts.query))
                query["token"] = key
                url = urlunparse(parts._replace(query=urlencode(query)))

        opener = urllib.request.build_opener(_HttpsOnlyRedirectHandler.build(limit=5))
        request = urllib.request.Request(url, headers={"User-Agent": "ApertureStudio/1.0"})
        digest = hashlib.sha256()
        size = 0
        declared = None
        with opener.open(request, timeout=60) as resp, os.fdopen(part_fd, "wb") as out:
            declared_raw = resp.headers.get("Content-Length")
            if declared_raw and declared_raw.isdigit():
                declared = int(declared_raw)
                if declared > max_bytes:
                    raise ValueError(f"file too large ({declared / 1e9:.1f} GB)")
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype:
                raise ValueError(
                    "server returned a web page instead of a file (login required? "
                    "for Civitai save your API key in the Model Manager first)"
                )
            while True:
                chunk = resp.read(8 * 1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                size += len(chunk)
                if size > max_bytes:
                    raise ValueError(f"file exceeds the {max_bytes / 1e9:g} GB limit")
        if declared is not None and size != declared:
            raise ValueError(
                f"download incomplete: got {size} of {declared} bytes"
            )
        if size < min_bytes:
            raise ValueError(
                f"file too small for a {'LoRA' if kind == 'lora' else 'SDXL checkpoint'} ({size / 1e6:.0f} MB)"
            )
        keys = _inspect_safetensors_header(part_path)  # also checks completeness
        if kind == "lora":
            _check_lora_signature(keys)
        else:
            _check_sdxl_signature(keys)
        if os.path.exists(final_path):  # re-check right before the rename
            raise ValueError(f"File appeared on the Volume during download: {final_path}")
        os.replace(part_path, final_path)
        part_path = None
        final_present = True  # set BEFORE commit: a failed commit must still clean up
        model_volume.commit()

        entry = {
            "name": name,
            "path": final_path,
            "kind": kind,
            "status": "active" if kind == "lora" else "staged",
            "source_url": url.split("?", 1)[0],
            "sha256": digest.hexdigest(),
            "size": size,
            "added_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        registry = read_model_registry_file()
        registry["models"].append(entry)
        write_model_registry_file(registry)
        print(
            f"APERTURE_MODELS {'lora active' if kind == 'lora' else 'staged'} name={name!r} "
            f"size={size} seconds={time.monotonic() - started:.0f}",
            flush=True,
        )
        if kind == "lora":
            return {"ok": True, "message": f"LoRA '{name}' ({size / 1e6:.0f} MB) verified and active.", "entry": entry}
        return {"ok": True, "message": f"Staged '{name}' ({size / 1e9:.2f} GB).", "entry": entry}

    except Exception as error:  # noqa: BLE001
        # Leave nothing behind: partial file, or a committed checkpoint whose
        # registry entry could not be written (otherwise a retry would be refused).
        if part_path:
            try:
                os.remove(part_path)
            except OSError:
                pass
        if final_present and final_path:
            try:
                os.remove(final_path)
                model_volume.commit()
            except Exception as cleanup_error:  # noqa: BLE001
                print(f"APERTURE_MODELS cleanup of {final_path} failed: {cleanup_error!r}", flush=True)
        return fail(f"Download/verification failed: {error}")


def dilate_mask(mask, size):
    """Square max-filter (mask dilation), identical output to
    PIL ImageFilter.MaxFilter(size=size) on an "L" image, but separable.

    PIL's rank filter sorts size*size samples per pixel, so its cost grows with
    the SQUARE of the filter size: measured on a 900x1024 mask, size 25 = 1.3 s,
    size 67 = 8.4 s, size 145 = 41 s, size 289 = over 120 s. Inpaint derives the
    size from Mask Blur * crop scale, so the default Mask Blur of 12 already
    lands around size 67 - i.e. ~8 s of GPU-container time per inpainted image,
    spent purely on a CPU filter. A max filter over a square window is separable
    (rows, then columns), which makes it O(size) instead of O(size^2):
    0.04-0.07 s for every size above. tools/dilate_mask_test.py checks 99
    mask/size combinations (binary and greyscale masks, border-touching shapes,
    size 1, and windows larger than the image); all are byte-identical.
    """
    import numpy as np

    size = int(size)
    radius = size // 2
    if radius <= 0:
        return mask.copy()
    array = np.asarray(mask, dtype=np.uint8)
    # Zero padding matches PIL, which expands the image with a black border
    # before ranking, so the dilation never wraps around an edge.
    # PIL pads by REPLICATING edge pixels (verified: MinFilter on an all-200
    # image returns 200 at the border, not 0). Zero padding gives the same
    # result for a MAX filter on uint8: a border window always already contains
    # the edge pixel the replica copies, and 0 can never raise a maximum. Zero
    # padding is used here because np.pad's constant mode is the cheaper one.
    rows = np.pad(array, ((0, 0), (radius, radius)), constant_values=0)
    rows = np.lib.stride_tricks.sliding_window_view(rows, size, axis=1).max(axis=-1)
    cols = np.pad(rows, ((radius, radius), (0, 0)), constant_values=0)
    cols = np.lib.stride_tricks.sliding_window_view(cols, size, axis=0).max(axis=-1)
    from PIL import Image as _DilateImage

    return _DilateImage.fromarray(np.ascontiguousarray(cols))


# ============================================================
# GPU WORKER
# ============================================================

@app.cls(
    image=gpu_image,
    gpu="L4",
    cpu=4.0,
    memory=16384,
    volumes={"/models": model_volume, "/config": config_volume},
    min_containers=0,
    max_containers=1,
    scaledown_window=GPU_SCALEDOWN_SECONDS,
    timeout=1200,
    startup_timeout=900,
    enable_memory_snapshot=True,
    experimental_options={
        "enable_gpu_snapshot": True,
    },
)
class Model:

    @modal.enter(snap=True)
    def load(self):

        import hashlib
        import os
        import torch
        import time as _startup_time

        _startup_started = _startup_time.monotonic()
        _startup_last = _startup_started
        _startup_parts = {}

        def _startup_mark(name):
            nonlocal _startup_last

            _now = _startup_time.monotonic()
            _seconds = _now - _startup_last

            _startup_parts[name] = _seconds
            _startup_last = _now

            print(
                "JUGGERNAUT_STARTUP_TIMING "
                f"stage={name} "
                f"seconds={_seconds:.3f}",
                flush=True,
            )

        from ultralytics import YOLO
        from huggingface_hub import hf_hub_download

        from diffusers import (
            StableDiffusionXLPipeline,
            StableDiffusionXLImg2ImgPipeline,
            DPMSolverMultistepScheduler,
        )

        from spandrel import (
            ImageModelDescriptor,
            ModelLoader,
        )

        _startup_mark("python_imports")

        torch.backends.cuda.matmul.allow_tf32 = True
        torch.set_float32_matmul_precision("high")

        model_path = (
            "/models/juggernautXL_ragnarokBy.safetensors"
        )

        if not os.path.isfile(model_path):
            raise FileNotFoundError(
                f"Juggernaut checkpoint not found: {model_path}"
            )

        # ----------------------------------------
        # ADetailer detector paths
        # ----------------------------------------

        def detector_path(filename):

            permanent = f"/models/adetailer/{filename}"

            if os.path.isfile(permanent):
                return permanent

            return hf_hub_download(
                repo_id="Bingsu/adetailer",
                filename=filename,
                local_dir="/tmp/adetailer",
            )

        face_path = detector_path(
            "face_yolov9c.pt"
        )

        hand_path = detector_path(
            "hand_yolov9c.pt"
        )

        _startup_mark("detector_paths")

        self.face_detector = YOLO(face_path)
        self.hand_detector = YOLO(hand_path)

        _startup_mark("yolo_init")

        # ----------------------------------------
        # Juggernaut SDXL
        # ----------------------------------------

        print("Loading Juggernaut Ragnarok...")

        self.pipe = (
            StableDiffusionXLPipeline.from_single_file(
                model_path,
                config=(
                    "stabilityai/"
                    "stable-diffusion-xl-base-1.0"
                ),
                torch_dtype=torch.float16,
                use_safetensors=True,
            )
        )

        _startup_mark("sdxl_from_single_file")

        self.pipe = self.pipe.to("cuda")

        self.pipe.text_encoder.to(
            device="cuda",
            dtype=torch.float16,
        )

        self.pipe.text_encoder_2.to(
            device="cuda",
            dtype=torch.float16,
        )

        _startup_mark("cuda_transfer")

        self._scheduler_base_config = dict(
            self.pipe.scheduler.config
        )

        self.pipe.scheduler = (
            DPMSolverMultistepScheduler.from_config(
                self._scheduler_base_config,
                algorithm_type="sde-dpmsolver++",
                use_karras_sigmas=True,
            )
        )

        self.pipe.enable_vae_tiling()

        # Optional fp16-fixed SDXL VAE (madebyollin/sdxl-vae-fp16-fix).
        # Kept alongside the checkpoint's own VAE; swapped per request.
        self.vae_original = self.pipe.vae
        self.vae_fixed = None
        fixed_vae_dir = "/models/sdxl-vae-fp16-fix"
        if os.path.isdir(fixed_vae_dir):
            try:
                from diffusers import AutoencoderKL

                self.vae_fixed = AutoencoderKL.from_pretrained(
                    fixed_vae_dir,
                    torch_dtype=torch.float16,
                ).to("cuda")
                self.vae_fixed.enable_tiling()
                print("Fixed fp16 VAE loaded.", flush=True)
            except Exception as error:  # noqa: BLE001
                self.vae_fixed = None
                print(f"Fixed VAE load failed: {error!r}", flush=True)
        else:
            print("Fixed VAE not present; using checkpoint VAE.", flush=True)

        _startup_mark("base_scheduler_setup")

        # Same components reused for detailer img2img
        self.img2img = (
            StableDiffusionXLImg2ImgPipeline(
                **self.pipe.components
            )
        )

        self.img2img.scheduler = (
            DPMSolverMultistepScheduler.from_config(
                self.img2img.scheduler.config,
                algorithm_type="sde-dpmsolver++",
                use_karras_sigmas=True,
            )
        )

        self.img2img.enable_vae_tiling()

        # Multi-model: the startup (snapshotted) pipeline is the first cache entry.
        self.current_model_name = DEFAULT_MODEL_NAME
        self._model_cache = {
            DEFAULT_MODEL_NAME: (self.pipe, self.img2img, self.pipe.vae),
        }

        _startup_mark("img2img_setup")

        # ----------------------------------------
        # NMKD Siax upscaler
        # ----------------------------------------

        upscaler_path = (
            "/opt/upscalers/"
            "4x_NMKD-Siax_200k.pth"
        )

        expected_sha256 = (
            "560424d9f68625713fc47e9e7289a98a"
            "abe1d744e1cd6a9ae5a35e9957fd127e"
        )

        sha = hashlib.sha256()

        with open(upscaler_path, "rb") as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                sha.update(chunk)

        actual = sha.hexdigest()

        _startup_mark("nmkd_checksum")

        if actual != expected_sha256:
            raise RuntimeError(
                "NMKD upscaler checksum failed."
            )

        self.upscaler = (
            ModelLoader().load_from_file(
                upscaler_path
            )
        )

        if not isinstance(
            self.upscaler,
            ImageModelDescriptor,
        ):
            raise RuntimeError(
                "NMKD file is not a supported "
                "image-to-image upscaler."
            )

        self.upscale_factor = int(
            self.upscaler.scale
        )

        _startup_mark("nmkd_model_load")

        _startup_total = (
            _startup_time.monotonic()
            - _startup_started
        )

        self.startup_timing = {
            **_startup_parts,
            "total": _startup_total,
        }

        print(
            "JUGGERNAUT_STARTUP_TIMING "
            f"total={_startup_total:.3f}s "
            + " ".join(
                f"{name}={seconds:.3f}s"
                for name, seconds
                in _startup_parts.items()
            ),
            flush=True,
        )

        print(
            "READY: Juggernaut + ADetailer + NMKD"
        )


    @modal.enter(snap=False)
    def snapshot_runtime_ready(self):
        """
        Runs after initial snapshot creation and after snapshot restore.
        Does not modify model state.
        """
        print(
            "JUGGERNAUT_SNAPSHOT_RUNTIME_READY",
            flush=True,
        )


    @modal.method()
    def ready(self):
        """Returns only after Modal container initialization is complete."""
        return True


    @modal.method()
    def test_load(self, model_name, ckpt_path):
        """Model Manager: load the checkpoint at `ckpt_path` into a throw-away
        pipeline and render one tiny image to prove it works. Returns a result
        dict; never raises. Deliberately independent of the registry and of the
        serving cache (`_model_cache` / `self.pipe`), so an untested model never
        has to be marked "active" and a failed test cannot disturb the pipeline
        the next user generation will use. `model_name` is only for logging."""
        import gc
        import os
        import time
        import torch

        from diffusers import StableDiffusionXLPipeline, DPMSolverMultistepScheduler

        started = time.monotonic()
        pipe = None
        try:
            # This method evicts the serving cache below; never do that while a
            # previous generation's worker thread may still be running.
            self._refuse_if_worker_busy()
            # Resolve BOTH sides: on Modal the mount point itself (/models) is a
            # symlink into /__modal/volumes/<id>, so comparing a resolved path
            # against the literal "/models" rejects every valid checkpoint.
            ckpt_path = os.path.realpath(str(ckpt_path or ""))
            models_real = os.path.realpath("/models")
            if (
                os.path.commonpath([ckpt_path, models_real]) != models_real
                or ckpt_path == models_real
            ):
                raise ValueError("checkpoint path must be on the models Volume")
            try:
                model_volume.reload()  # staged after this container started
            except Exception as error:  # noqa: BLE001
                print(f"APERTURE_MODELS test_load volume reload skipped: {error!r}", flush=True)
            if not os.path.isfile(ckpt_path):
                raise FileNotFoundError(f"checkpoint not found on volume: {ckpt_path}")

            # Free the serving pipeline's VRAM first on 24 GB cards; it is reloaded
            # lazily by _ensure_model on the next generation (same as an LRU eviction).
            # The cache tuple AND the serving attributes must both be dropped —
            # otherwise self.pipe keeps the weights alive and nothing is freed.
            total_gb = torch.cuda.get_device_properties(0).total_memory / 1e9
            if total_gb < 40:
                if hasattr(self, "_model_cache"):
                    for cached in list(self._model_cache):
                        pipe_e, img_e, _vae_e = self._model_cache.pop(cached)
                        del pipe_e, img_e, _vae_e
                        print(f"JUGGERNAUT_MODEL evicted={cached} reason=test_load", flush=True)
                else:
                    self._model_cache = {}
                self.pipe = self.img2img = self.vae_original = None
                self.current_model_name = None
                gc.collect()
                torch.cuda.empty_cache()

            pipe = StableDiffusionXLPipeline.from_single_file(
                ckpt_path,
                config="stabilityai/stable-diffusion-xl-base-1.0",
                torch_dtype=torch.float16,
                use_safetensors=True,
            ).to("cuda")
            pipe.scheduler = DPMSolverMultistepScheduler.from_config(
                self._scheduler_base_config,
                algorithm_type="sde-dpmsolver++",
                use_karras_sigmas=True,
            )
            pipe.enable_vae_tiling()
            generator = torch.Generator(device="cuda").manual_seed(12345)
            with torch.inference_mode():
                image = pipe(
                    prompt="a photo of a red apple on a wooden table",
                    negative_prompt="blurry",
                    width=512,
                    height=512,
                    num_inference_steps=4,
                    guidance_scale=3.5,
                    generator=generator,
                ).images[0]
            if image.size != (512, 512):
                raise RuntimeError(f"unexpected output size {image.size}")
            seconds = time.monotonic() - started
            print(f"APERTURE_MODELS test_load ok name={model_name!r} seconds={seconds:.1f}", flush=True)
            return {"ok": True, "seconds": round(seconds, 1),
                    "message": f"Loaded and rendered a 512px test image in {seconds:.0f} s."}
        except Exception as error:  # noqa: BLE001
            print(f"APERTURE_MODELS test_load FAILED name={model_name!r}: {error!r}", flush=True)
            return {"ok": False, "seconds": round(time.monotonic() - started, 1),
                    "message": f"{type(error).__name__}: {str(error)[:300]}"}
        finally:
            del pipe
            gc.collect()
            torch.cuda.empty_cache()


    # ========================================================
    # DETAILER HELPERS
    # ========================================================

    def expand_box(
        self,
        box,
        image_width,
        image_height,
        padding,
    ):

        x1, y1, x2, y2 = box

        w = x2 - x1
        h = y2 - y1

        x1 -= w * padding
        x2 += w * padding
        y1 -= h * padding
        y2 += h * padding

        return (
            max(0, int(x1)),
            max(0, int(y1)),
            min(image_width, int(x2)),
            min(image_height, int(y2)),
        )


    def feather_paste(
        self,
        base,
        enhanced,
        box,
    ):

        from PIL import (
            Image,
            ImageDraw,
            ImageFilter,
        )

        x1, y1, x2, y2 = box

        width = x2 - x1
        height = y2 - y1

        enhanced = enhanced.resize(
            (width, height),
            Image.Resampling.LANCZOS,
        )

        edge = max(
            6,
            min(
                24,
                width // 8,
                height // 8,
            ),
        )

        mask = Image.new(
            "L",
            (width, height),
            0,
        )

        draw = ImageDraw.Draw(mask)

        draw.rectangle(
            (
                edge,
                edge,
                max(edge, width - edge - 1),
                max(edge, height - edge - 1),
            ),
            fill=255,
        )

        mask = mask.filter(
            ImageFilter.GaussianBlur(
                edge / 2
            )
        )

        base.paste(
            enhanced,
            (x1, y1),
            mask,
        )

        return base


    def _set_sampler(self, sampler_name):
        from diffusers import (
            DPMSolverMultistepScheduler,
            EulerDiscreteScheduler,
            EulerAncestralDiscreteScheduler,
        )

        name = str(
            sampler_name or
            "DPM++ 2M SDE Karras"
        ).strip()

        valid = {
            "DPM++ 2M SDE Karras",
            "DPM++ 2M Karras",
            "DPM++ 2M SDE",
            "DPM++ 2M",
            "Euler",
            "Euler a",
        }

        if name not in valid:
            raise ValueError(
                f"Unsupported sampler: {name}"
            )

        base_config = dict(
            self._scheduler_base_config
        )

        def make_scheduler():

            if name == "DPM++ 2M SDE Karras":
                return (
                    DPMSolverMultistepScheduler.from_config(
                        base_config,
                        algorithm_type="sde-dpmsolver++",
                        use_karras_sigmas=True,
                    )
                )

            if name == "DPM++ 2M Karras":
                return (
                    DPMSolverMultistepScheduler.from_config(
                        base_config,
                        algorithm_type="dpmsolver++",
                        use_karras_sigmas=True,
                    )
                )

            if name == "DPM++ 2M SDE":
                return (
                    DPMSolverMultistepScheduler.from_config(
                        base_config,
                        algorithm_type="sde-dpmsolver++",
                        use_karras_sigmas=False,
                    )
                )

            if name == "DPM++ 2M":
                return (
                    DPMSolverMultistepScheduler.from_config(
                        base_config,
                        algorithm_type="dpmsolver++",
                        use_karras_sigmas=False,
                    )
                )

            if name == "Euler":
                return (
                    EulerDiscreteScheduler.from_config(
                        base_config,
                    )
                )

            return (
                EulerAncestralDiscreteScheduler.from_config(
                    base_config,
                )
            )

        self.pipe.scheduler = make_scheduler()
        self.img2img.scheduler = make_scheduler()

        print(
            f"JUGGERNAUT_SAMPLER "
            f"name={name} "
            f"base={type(self.pipe.scheduler).__name__} "
            f"detailer={type(self.img2img.scheduler).__name__}",
            flush=True,
        )


    def _prompt_conditioning_kwargs(
        self,
        prompt,
        negative_prompt,
        stage="base",
        return_metadata=False,
    ):
        """
        Preserve native Diffusers conditioning for ordinary
        short prompts. Use sd_embed only when CLIP length is
        exceeded or A1111-style weighting syntax is present.
        """

        prompt = str(prompt or "")
        negative_prompt = str(
            negative_prompt or ""
        )

        tokenizer_1 = self.pipe.tokenizer
        tokenizer_2 = self.pipe.tokenizer_2

        p1 = len(
            tokenizer_1.tokenize(prompt)
        ) + 2
        p2 = len(
            tokenizer_2.tokenize(prompt)
        ) + 2

        n1 = len(
            tokenizer_1.tokenize(
                negative_prompt
            )
        ) + 2
        n2 = len(
            tokenizer_2.tokenize(
                negative_prompt
            )
        ) + 2

        limit_1 = int(
            tokenizer_1.model_max_length
        )
        limit_2 = int(
            tokenizer_2.model_max_length
        )

        long_prompt = (
            p1 > limit_1
            or p2 > limit_2
            or n1 > limit_1
            or n2 > limit_2
        )

        # In A1111 syntax, parentheses/square brackets
        # participate in prompt weighting.
        weighted_syntax = any(
            ch in (prompt + negative_prompt)
            for ch in "()[]"
        )

        positive_weighted_syntax = any(
            ch in prompt
            for ch in "()[]"
        )

        negative_weighted_syntax = any(
            ch in negative_prompt
            for ch in "()[]"
        )

        prompt_meta = {
            "mode": "native",
            "positive_tokens_1": int(p1),
            "positive_tokens_2": int(p2),
            "negative_tokens_1": int(n1),
            "negative_tokens_2": int(n2),
            "limit_1": int(limit_1),
            "limit_2": int(limit_2),
            "long_prompt": bool(long_prompt),
            "weighted_syntax": bool(weighted_syntax),
            "positive_weighted":
                bool(positive_weighted_syntax),
            "negative_weighted":
                bool(negative_weighted_syntax),
            "embed_sequence": None,
            "chunks": 1,
        }

        if not (
            long_prompt
            or weighted_syntax
        ):
            print(
                "JUGGERNAUT_PROMPT_ENCODING "
                f"stage={stage} "
                "mode=native "
                f"positive_tokens={p1}/{p2} "
                f"negative_tokens={n1}/{n2} "
                f"limits={limit_1}/{limit_2}",
                flush=True,
            )

            result = {
                "prompt": prompt,
                "negative_prompt": negative_prompt,
            }

            if return_metadata:
                return result, prompt_meta

            return result

        from sd_embed.embedding_funcs import (
            get_weighted_text_embeddings_sdxl,
        )

        (
            prompt_embeds,
            negative_prompt_embeds,
            pooled_prompt_embeds,
            negative_pooled_prompt_embeds,
        ) = get_weighted_text_embeddings_sdxl(
            self.pipe,
            prompt=prompt,
            neg_prompt=negative_prompt,
        )

        if (
            prompt_embeds is None
            or negative_prompt_embeds is None
            or pooled_prompt_embeds is None
            or negative_pooled_prompt_embeds is None
        ):
            raise RuntimeError(
                "sd_embed returned incomplete "
                "SDXL conditioning"
            )

        if (
            prompt_embeds.shape[1]
            != negative_prompt_embeds.shape[1]
        ):
            raise RuntimeError(
                "Positive/negative embedding "
                "length mismatch"
            )

        sequence_length = int(
            prompt_embeds.shape[1]
        )

        block_length = min(
            limit_1,
            limit_2,
        )

        chunks = max(
            1,
            (
                sequence_length
                + block_length
                - 1
            ) // block_length,
        )

        prompt_meta["mode"] = "long_weighted"
        prompt_meta["embed_sequence"] = sequence_length
        prompt_meta["chunks"] = chunks

        print(
            "JUGGERNAUT_PROMPT_ENCODING "
            f"stage={stage} "
            "mode=long_weighted "
            f"positive_tokens={p1}/{p2} "
            f"negative_tokens={n1}/{n2} "
            f"embed_sequence={sequence_length} "
            f"chunks={chunks}",
            flush=True,
        )

        result = {
            "prompt_embeds":
                prompt_embeds,
            "negative_prompt_embeds":
                negative_prompt_embeds,
            "pooled_prompt_embeds":
                pooled_prompt_embeds,
            "negative_pooled_prompt_embeds":
                negative_pooled_prompt_embeds,
        }

        if return_metadata:
            return result, prompt_meta

        return result


    def detail_regions(
        self,
        image,
        detector,
        prompt,
        negative_prompt,
        confidence,
        strength,
        steps,
        cfg,
        seed,
        padding,
        max_regions,
    ):

        import torch
        from PIL import Image

        prediction = detector.predict(
            source=image,
            conf=float(confidence),
            device="cpu",
            verbose=False,
        )[0]

        if prediction.boxes is None:
            return image

        boxes = (
            prediction.boxes.xyxy
            .cpu()
            .tolist()
        )

        if not boxes:
            return image

        boxes = sorted(
            boxes,
            key=lambda b:
                (b[2] - b[0])
                * (b[3] - b[1]),
            reverse=True,
        )[:int(max_regions)]

        result = image.copy()

        for index, raw_box in enumerate(boxes):

            box = self.expand_box(
                raw_box,
                result.width,
                result.height,
                padding,
            )

            x1, y1, x2, y2 = box

            crop = result.crop(box)

            if (
                crop.width < 32
                or crop.height < 32
            ):
                continue

            scale = (
                640
                / max(
                    crop.width,
                    crop.height,
                )
            )

            target_w = int(
                round(
                    crop.width
                    * scale
                    / 64
                )
                * 64
            )

            target_h = int(
                round(
                    crop.height
                    * scale
                    / 64
                )
                * 64
            )

            target_w = min(
                768,
                max(256, target_w),
            )

            target_h = min(
                768,
                max(256, target_h),
            )

            init_image = crop.resize(
                (target_w, target_h),
                Image.Resampling.LANCZOS,
            )

            generator = torch.Generator(
                device="cuda"
            ).manual_seed(
                int(seed)
                + index
                + 10000
            )

            prompt_kwargs = (
                self._prompt_conditioning_kwargs(
                    prompt,
                    negative_prompt,
                    stage="detailer",
                )
            )

            enhanced = self.img2img(
                **prompt_kwargs,
                image=init_image,
                strength=float(strength),
                num_inference_steps=int(steps),
                guidance_scale=float(cfg),
                generator=generator,
            ).images[0]

            result = self.feather_paste(
                result,
                enhanced,
                box,
            )

        return result



    # ========================================================
    # INPAINTING (only-masked crop-and-stitch)
    # ========================================================

    @modal.method()
    def inpaint_one_progress(
        self,
        image_png,
        mask_png,
        prompt,
        negative_prompt,
        sampler,
        steps,
        cfg,
        strength,
        mask_blur,
        padding,
        seed,
        only_masked=True,
        hires_refine=False,
        refine_strength=0.25,
        refine_steps=12,
        model_name=DEFAULT_MODEL_NAME,
        target_side=1024,
    ):
        """Re-paint only the white area of `mask_png` inside `image_png`.

        The masked region (+padding) is cropped, scaled so its long side is
        ~target_side (so small areas get full model resolution), inpainted
        with the active model's components, scaled back and composited with
        a feathered mask so the rest of the image stays pixel-identical.
        """

        import gc
        import io
        import torch
        from PIL import Image, ImageFilter
        from diffusers import StableDiffusionXLInpaintPipeline

        try:
            self._ensure_model(model_name)
            self._set_sampler(sampler)
            yield ("progress", 2, "Preparing inpaint", None)

            image = Image.open(io.BytesIO(image_png)).convert("RGB")
            mask = Image.open(io.BytesIO(mask_png)).convert("L")
            if mask.size != image.size:
                mask = mask.resize(image.size, Image.Resampling.NEAREST)
            mask = mask.point(lambda v: 255 if v > 127 else 0)
            bbox = mask.getbbox()
            if bbox is None:
                raise ValueError(
                    "Mask is empty - paint the area you want to change."
                )

            W, H = image.size
            pad = max(0, int(padding))
            if bool(only_masked):
                x0, y0, x1, y1 = bbox
                x0 = max(0, x0 - pad)
                y0 = max(0, y0 - pad)
                x1 = min(W, x1 + pad)
                y1 = min(H, y1 + pad)
            else:
                x0, y0, x1, y1 = 0, 0, W, H
            cw, ch = x1 - x0, y1 - y0

            scale = float(target_side) / float(max(cw, ch))
            scale = min(max(scale, 0.5), 3.0)
            ww = max(64, int(round(cw * scale / 8)) * 8)
            wh = max(64, int(round(ch * scale / 8)) * 8)

            crop_img = image.crop((x0, y0, x1, y1)).resize(
                (ww, wh), Image.Resampling.LANCZOS
            )
            crop_mask = mask.crop((x0, y0, x1, y1)).resize(
                (ww, wh), Image.Resampling.NEAREST
            )

            blur = max(0.0, float(mask_blur)) * scale
            if blur > 0:
                grow = int(round(blur)) * 2 + 1
                # Same result as ImageFilter.MaxFilter(size=grow), ~190x faster
                # at the default Mask Blur; see dilate_mask().
                pipe_mask = dilate_mask(crop_mask, grow)
                soft_mask = pipe_mask.filter(ImageFilter.GaussianBlur(blur))
            else:
                pipe_mask = crop_mask
                soft_mask = crop_mask

            inpaint = StableDiffusionXLInpaintPipeline(**self.pipe.components)
            inpaint.scheduler = self.pipe.scheduler
            inpaint.enable_vae_tiling()
            inpaint.set_progress_bar_config(disable=True)

            generator = torch.Generator(device="cuda").manual_seed(int(seed))
            prompt_kwargs = self._prompt_conditioning_kwargs(
                prompt,
                negative_prompt,
                stage="inpaint",
            )
            strength_f = min(max(float(strength), 0.05), 1.0)

            yield (
                "progress",
                10,
                f"Inpainting {ww}x{wh} - strength {strength_f:.2f}",
                None,
            )
            with torch.inference_mode():
                out = inpaint(
                    **prompt_kwargs,
                    image=crop_img,
                    mask_image=pipe_mask,
                    strength=strength_f,
                    num_inference_steps=int(steps),
                    guidance_scale=float(cfg),
                    width=ww,
                    height=wh,
                    generator=generator,
                ).images[0]
            yield ("progress", 80, "Inpaint complete", None)

            if bool(hires_refine):
                yield (
                    "progress",
                    83,
                    f"Refine {float(refine_strength):.2f}",
                    None,
                )
                out = self.hires_refine(
                    out,
                    prompt,
                    negative_prompt,
                    refine_strength,
                    refine_steps,
                    cfg,
                    seed,
                )

            yield ("progress", 94, "Compositing", None)
            out_back = out.resize((cw, ch), Image.Resampling.LANCZOS)
            soft_back = soft_mask.resize((cw, ch), Image.Resampling.LANCZOS)
            region = image.crop((x0, y0, x1, y1))
            merged = Image.composite(out_back, region, soft_back)
            result = image.copy()
            result.paste(merged, (x0, y0))

            buffer = io.BytesIO()
            result.save(buffer, format="PNG", compress_level=1)

            del inpaint, out, out_back, merged
            gc.collect()
            torch.cuda.empty_cache()

            print(
                "JUGGERNAUT_INPAINT "
                f"model={model_name} crop={cw}x{ch} work={ww}x{wh} "
                f"strength={strength_f:.2f} blur={mask_blur} pad={pad} "
                f"steps={int(steps)} cfg={float(cfg):g}",
                flush=True,
            )
            yield (
                "done",
                100,
                "Complete",
                (buffer.getvalue(), int(seed), result.size[0], result.size[1], ww, wh),
            )
        except Exception as exc:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            yield ("error", 0, str(exc), None)

    # ========================================================
    # MODEL SELECTION (on-demand load, small VRAM cache)
    # ========================================================

    def _refuse_if_worker_busy(self):
        """Every method that evicts, reloads or replaces the serving pipeline
        (self.pipe / self.img2img / _model_cache) must call this first.

        A previous request's generation worker thread can outlive its input
        (client cancellation or Modal's input timeout interrupt the join in
        generate_one_progress; the daemon thread itself cannot be stopped).
        `_worker_busy` is set before that thread starts and cleared only after a
        completed join — or here, once the thread is observed to have ended.
        While it is alive, refuse rather than touch shared state underneath it."""
        busy = getattr(self, "_worker_busy", None)
        if busy is not None:
            if busy.is_alive():
                raise RuntimeError(
                    "The previous generation is still finishing on this GPU container; "
                    "please retry in a moment."
                )
            self._worker_busy = None

    def _ensure_model(self, model_name):
        """Make `model_name` the active pipeline; load it from the Volume
        on first use. Keeps 1 pipeline resident on 24 GB GPUs, 2 on >= 40 GB."""

        import gc
        import os
        import time
        import torch

        from diffusers import (
            StableDiffusionXLPipeline,
            StableDiffusionXLImg2ImgPipeline,
            DPMSolverMultistepScheduler,
        )

        name = str(model_name or DEFAULT_MODEL_NAME).strip()
        # Built-ins need no Volume access. For registry models always re-read the
        # Volume so this warm container sees additions, deactivations and path
        # changes made after it was started (a mounted Volume view is otherwise
        # frozen until reload()).
        registry = load_model_registry(reload_volume=name not in MODEL_REGISTRY)
        if name not in registry:
            raise ValueError(f"Unknown model: {name}")

        if not hasattr(self, "_model_cache"):
            self.current_model_name = DEFAULT_MODEL_NAME
            self._model_cache = {
                DEFAULT_MODEL_NAME: (self.pipe, self.img2img, self.pipe.vae),
            }
        # Checkpoint path each cached pipeline was loaded from (registry models
        # only), so a path change in models.json evicts the stale pipeline.
        if not hasattr(self, "_model_ckpt"):
            self._model_ckpt = {}

        def _evict(evict_name, reason):
            """Drop a cached pipeline AND the serving references to it, so its
            VRAM is really released before another checkpoint is loaded."""
            pipe_e, img_e, _vae_e = self._model_cache.pop(evict_name)
            if evict_name == self.current_model_name:
                self.pipe = self.img2img = self.vae_original = None
                self.current_model_name = None
            del pipe_e, img_e, _vae_e
            gc.collect()
            torch.cuda.empty_cache()
            print(f"JUGGERNAUT_MODEL evicted={evict_name} reason={reason}", flush=True)

        ckpt = registry[name]
        self._refuse_if_worker_busy()
        # A previous request could not unload its LoRA cleanly: drop the tainted
        # pipeline so this request loads the checkpoint fresh from disk.
        if getattr(self, "_pipeline_dirty", False):
            self._pipeline_dirty = False
            if self.current_model_name in self._model_cache:
                _evict(self.current_model_name, "lora_unload_failed")
            else:
                self.pipe = self.img2img = self.vae_original = None
                self.current_model_name = None
        if (
            name in self._model_cache
            and name not in MODEL_REGISTRY
            and self._model_ckpt.get(name) != ckpt
        ):
            _evict(name, "path_changed")

        if name == self.current_model_name and name in self._model_cache:
            return

        if name not in self._model_cache:
            if not os.path.isfile(ckpt):
                raise FileNotFoundError(
                    f"Checkpoint not found on volume: {ckpt}"
                )

            total_gb = torch.cuda.get_device_properties(0).total_memory / 1e9
            max_resident = 2 if total_gb >= 40 else 1
            while len(self._model_cache) >= max_resident:
                _evict(next(iter(self._model_cache)), "lru")

            started = time.monotonic()
            pipe = StableDiffusionXLPipeline.from_single_file(
                ckpt,
                config="stabilityai/stable-diffusion-xl-base-1.0",
                torch_dtype=torch.float16,
                use_safetensors=True,
            ).to("cuda")
            pipe.text_encoder.to(device="cuda", dtype=torch.float16)
            pipe.text_encoder_2.to(device="cuda", dtype=torch.float16)
            pipe.scheduler = DPMSolverMultistepScheduler.from_config(
                self._scheduler_base_config,
                algorithm_type="sde-dpmsolver++",
                use_karras_sigmas=True,
            )
            pipe.enable_vae_tiling()

            img2img = StableDiffusionXLImg2ImgPipeline(**pipe.components)
            img2img.scheduler = DPMSolverMultistepScheduler.from_config(
                self._scheduler_base_config,
                algorithm_type="sde-dpmsolver++",
                use_karras_sigmas=True,
            )
            img2img.enable_vae_tiling()

            self._model_cache[name] = (pipe, img2img, pipe.vae)
            self._model_ckpt[name] = ckpt
            print(
                f"JUGGERNAUT_MODEL loaded={name} "
                f"seconds={time.monotonic() - started:.1f}",
                flush=True,
            )

        entry = self._model_cache.pop(name)
        self._model_cache[name] = entry  # LRU: most recent last
        self.pipe, self.img2img, self.vae_original = entry
        self.current_model_name = name
        print(f"JUGGERNAUT_MODEL active={name}", flush=True)

    # ========================================================
    # VAE SELECTION
    # ========================================================

    def _select_vae(self, use_fixed):
        """Point both pipelines at the fixed or the original VAE."""

        target = (
            self.vae_fixed
            if (use_fixed and getattr(self, "vae_fixed", None) is not None)
            else getattr(self, "vae_original", self.pipe.vae)
        )
        if self.pipe.vae is not target:
            self.pipe.vae = target
            self.img2img.vae = target
            print(
                "JUGGERNAUT_VAE "
                f"{'fp16-fix' if target is self.vae_fixed else 'checkpoint'}",
                flush=True,
            )

    # ========================================================
    # HIRES REFINE (img2img texture pass after upscale)
    # ========================================================

    def hires_refine(
        self,
        image,
        prompt,
        negative_prompt,
        strength,
        refine_steps,
        cfg,
        seed,
    ):
        """Re-render fine detail at the upscaled resolution.

        The upscaler only enlarges pixels; this pass lets the diffusion
        model paint real skin/hair/fabric texture at the new size.
        `refine_steps` is the number of *actual* denoising steps, so the
        scheduler step count is scaled by 1/strength.
        """

        import gc
        import math
        import torch

        strength = min(max(float(strength), 0.05), 0.75)
        refine_steps = max(int(refine_steps), 4)
        scheduler_steps = int(
            math.ceil(refine_steps / strength)
        )

        width, height = image.size
        work_w = (width // 8) * 8
        work_h = (height // 8) * 8
        work = image
        if (work_w, work_h) != (width, height):
            work = image.resize((work_w, work_h))

        generator = torch.Generator(
            device="cuda"
        ).manual_seed(int(seed) + 777)

        prompt_kwargs = self._prompt_conditioning_kwargs(
            prompt,
            negative_prompt,
            stage="refine",
        )

        with torch.inference_mode():
            refined = self.img2img(
                **prompt_kwargs,
                image=work,
                strength=strength,
                num_inference_steps=scheduler_steps,
                guidance_scale=float(cfg),
                generator=generator,
            ).images[0]

        if refined.size != image.size:
            refined = refined.resize(image.size)

        del work
        gc.collect()
        torch.cuda.empty_cache()

        print(
            "JUGGERNAUT_REFINE "
            f"size={image.size[0]}x{image.size[1]} "
            f"strength={strength:.2f} "
            f"steps={refine_steps} "
            f"scheduler_steps={scheduler_steps}",
            flush=True,
        )
        return refined

    # ========================================================
    # NMKD CUSTOM UPSCALE
    # ========================================================

    def nmkd_upscale(self, image, target_scale):

        import gc
        import numpy as np
        import torch

        from PIL import Image

        target_scale = float(target_scale)

        if target_scale <= 1.0:
            return image

        if target_scale > 4.0:
            raise ValueError(
                "Upscale must be between 1.0x and 4.0x."
            )

        self.upscaler.cuda().eval()

        model_scale = self.upscale_factor

        tile_size = 192
        padding = 16

        width, height = image.size

        full_4x = Image.new(
            "RGB",
            (
                width * model_scale,
                height * model_scale,
            ),
        )

        try:

            with torch.inference_mode():

                for y in range(
                    0,
                    height,
                    tile_size,
                ):

                    for x in range(
                        0,
                        width,
                        tile_size,
                    ):

                        core_x2 = min(
                            x + tile_size,
                            width,
                        )

                        core_y2 = min(
                            y + tile_size,
                            height,
                        )

                        x0 = max(
                            0,
                            x - padding,
                        )

                        y0 = max(
                            0,
                            y - padding,
                        )

                        x1 = min(
                            width,
                            core_x2 + padding,
                        )

                        y1 = min(
                            height,
                            core_y2 + padding,
                        )

                        patch = image.crop(
                            (x0, y0, x1, y1)
                        ).convert("RGB")

                        array = (
                            np.asarray(patch)
                            .astype(np.float32)
                            / 255.0
                        )

                        tensor = (
                            torch.from_numpy(array)
                            .permute(2, 0, 1)
                            .unsqueeze(0)
                            .to("cuda")
                        )

                        prediction = (
                            self.upscaler(tensor)
                            .clamp(0, 1)[0]
                        )

                        prediction = (
                            prediction
                            .permute(1, 2, 0)
                            .float()
                            .cpu()
                            .numpy()
                        )

                        pred_image = (
                            Image.fromarray(
                                np.clip(
                                    np.rint(
                                        prediction * 255.0
                                    ),
                                    0,
                                    255,
                                ).astype(np.uint8)
                            )
                        )

                        left = (
                            x - x0
                        ) * model_scale

                        top = (
                            y - y0
                        ) * model_scale

                        right = (
                            left
                            + (core_x2 - x)
                            * model_scale
                        )

                        bottom = (
                            top
                            + (core_y2 - y)
                            * model_scale
                        )

                        core = pred_image.crop(
                            (
                                left,
                                top,
                                right,
                                bottom,
                            )
                        )

                        full_4x.paste(
                            core,
                            (
                                x * model_scale,
                                y * model_scale,
                            ),
                        )

                        del (
                            patch,
                            array,
                            tensor,
                            prediction,
                            pred_image,
                            core,
                        )

        finally:

            self.upscaler.cpu()

            gc.collect()
            torch.cuda.empty_cache()

        final_width = max(
            1,
            int(round(width * target_scale)),
        )

        final_height = max(
            1,
            int(round(height * target_scale)),
        )

        if abs(target_scale - 4.0) < 0.0001:

            result = full_4x

        else:

            result = full_4x.resize(
                (
                    final_width,
                    final_height,
                ),
                Image.Resampling.LANCZOS,
            )

            del full_4x

        return result


    # ========================================================
    # GENERATE ONE IMAGE
    # ========================================================

    @modal.method()
    def generate_one(
        self,
        prompt,
        negative_prompt,
        mode,
        requested_width,
        requested_height,
        main_steps,
        cfg,
        upscale_factor,
        detail_steps,
        seed,
        face_detailer,
        face_prompt,
        face_confidence,
        hand_detailer,
        hand_prompt,
        hand_confidence,
        detail_strength,
    ):

        import gc
        import io
        import torch

        from PIL import Image

        requested_width = int(requested_width)
        requested_height = int(requested_height)

        main_steps = int(main_steps)
        detail_steps = int(detail_steps)

        cfg = float(cfg)
        upscale_factor = float(upscale_factor)

        # SDXL latent dimensions must be divisible by 8.
        # User's requested dimensions are restored afterwards.
        internal_width = (
            (requested_width + 7) // 8
        ) * 8

        internal_height = (
            (requested_height + 7) // 8
        ) * 8

        generator = torch.Generator(
            device="cuda"
        ).manual_seed(
            int(seed)
        )

        # ----------------------------------------
        # Base SDXL generation
        # ----------------------------------------

        prompt_kwargs = (
            self._prompt_conditioning_kwargs(
                prompt,
                negative_prompt,
                stage="base",
            )
        )

        image = self.pipe(
            **prompt_kwargs,
            width=internal_width,
            height=internal_height,
            num_inference_steps=main_steps,
            guidance_scale=cfg,
            generator=generator,
        ).images[0]

        # ----------------------------------------
        # Face Detailer
        # ----------------------------------------

        if face_detailer:

            actual_face_prompt = (
                face_prompt.strip()
                if face_prompt.strip()
                else prompt
            )

            image = self.detail_regions(
                image=image,
                detector=self.face_detector,
                prompt=actual_face_prompt,
                negative_prompt=negative_prompt,
                confidence=face_confidence,
                strength=detail_strength,
                steps=detail_steps,
                cfg=cfg,
                seed=seed,
                padding=0.38,
                max_regions=3,
            )

        # ----------------------------------------
        # Hand Detailer
        # ----------------------------------------

        if hand_detailer:

            actual_hand_prompt = (
                hand_prompt.strip()
                if hand_prompt.strip()
                else (
                    "realistic human hands, "
                    "five natural fingers, "
                    "correct hand anatomy, "
                    "natural skin texture"
                )
            )

            image = self.detail_regions(
                image=image,
                detector=self.hand_detector,
                prompt=actual_hand_prompt,
                negative_prompt=negative_prompt,
                confidence=hand_confidence,
                strength=detail_strength,
                steps=detail_steps,
                cfg=cfg,
                seed=int(seed) + 50000,
                padding=0.45,
                max_regions=4,
            )

        # ----------------------------------------
        # Restore exact requested resolution
        # ----------------------------------------

        if image.size != (
            requested_width,
            requested_height,
        ):

            image = image.resize(
                (
                    requested_width,
                    requested_height,
                ),
                Image.Resampling.LANCZOS,
            )

        # ----------------------------------------
        # User-selected upscale
        # ----------------------------------------

        if upscale_factor > 1.0:

            image = self.nmkd_upscale(
                image,
                upscale_factor,
            )

        # ----------------------------------------
        # PNG only in memory
        # ----------------------------------------

        buffer = io.BytesIO()

        image.save(
            buffer,
            format="PNG",
            compress_level=1,
        )

        final_width, final_height = image.size

        del image

        gc.collect()
        torch.cuda.empty_cache()

        return (
            buffer.getvalue(),
            int(seed),
            final_width,
            final_height,
            internal_width,
            internal_height,
        )



    # ========================================================
    # GENERATE ONE IMAGE WITH LIVE PROGRESS
    # ========================================================

    @modal.method()
    def generate_one_progress(
        self,
        prompt,
        negative_prompt,
        mode,
        sampler,
        requested_width,
        requested_height,
        main_steps,
        cfg,
        upscale_factor,
        detail_steps,
        seed,
        face_detailer,
        face_prompt,
        face_confidence,
        hand_detailer,
        hand_prompt,
        hand_confidence,
        detail_strength,
        hires_refine=False,
        refine_strength=0.30,
        refine_steps=12,
        use_fixed_vae=False,
        model_name=DEFAULT_MODEL_NAME,
        lora_path="",
        lora_strength=0.8,
    ):

        self._ensure_model(model_name)
        self._set_sampler(sampler)
        self._select_vae(bool(use_fixed_vae))

        import gc
        import io
        import queue
        import threading
        import torch

        # Optional LoRA for this request only. Validated here; loaded INSIDE the
        # worker thread (first thing in its try) and unloaded in that thread's
        # finally, so load + unload share one lifecycle and a failure anywhere in
        # the multi-component load (UNet → text_encoder → text_encoder_2) is
        # still cleaned up. self.img2img shares those modules (pipe.components).
        lora_path = str(lora_path or "").strip()
        _lora_target = None  # (resolved path, strength) or None
        if lora_path:
            import os as _lora_os
            lora_real = _lora_os.path.realpath(lora_path)
            lora_root = _lora_os.path.realpath(LORA_DIR)
            if _lora_os.path.commonpath([lora_real, lora_root]) != lora_root:
                raise ValueError(f"LoRA path is not under {LORA_DIR}: {lora_path}")
            if not _lora_os.path.isfile(lora_real):
                # A LoRA committed by the downloader after this container started
                # is invisible until the models Volume is reloaded.
                try:
                    model_volume.reload()
                except Exception as error:  # noqa: BLE001
                    print(f"JUGGERNAUT_LORA volume reload skipped: {error!r}", flush=True)
            if not _lora_os.path.isfile(lora_real):
                raise ValueError(f"LoRA not found on the models Volume: {lora_path}")
            _lora_target = (lora_real, min(max(float(lora_strength), 0.0), 2.0))
        lora_state = {"loaded": False}

        from PIL import Image

        events = queue.Queue()

        requested_width = int(requested_width)
        requested_height = int(requested_height)

        main_steps = int(main_steps)
        detail_steps = int(detail_steps)

        cfg = float(cfg)
        upscale_factor = float(upscale_factor)

        internal_width = (
            (requested_width + 7) // 8
        ) * 8

        internal_height = (
            (requested_height + 7) // 8
        ) * 8


        def run_generation():

            try:
                if _lora_target is not None:
                    # Mark loaded BEFORE calling into diffusers: load_lora_weights
                    # injects UNet, then text_encoder, then text_encoder_2, and a
                    # failure after the first step must still be unloaded.
                    lora_state["loaded"] = True
                    self.pipe.load_lora_weights(_lora_target[0], adapter_name="ui")
                    self.pipe.set_adapters(["ui"], _lora_target[1])
                    print(f"JUGGERNAUT_LORA loaded={_lora_target[0]} strength={_lora_target[1]:.2f}", flush=True)

                events.put(
                    (
                        "progress",
                        1,
                        "Preparing GPU",
                        None,
                    )
                )

                generator = torch.Generator(
                    device="cuda"
                ).manual_seed(int(seed))


                # --------------------------------------------
                # Real SDXL denoising-step progress
                # --------------------------------------------

                def diffusion_callback(
                    pipeline,
                    step_index,
                    timestep,
                    callback_kwargs,
                ):

                    fraction = (
                        (step_index + 1)
                        / max(main_steps, 1)
                    )

                    percent = int(
                        2 + fraction * 78
                    )

                    percent = min(
                        percent,
                        80,
                    )

                    events.put(
                        (
                            "progress",
                            percent,
                            (
                                f"Diffusion "
                                f"{step_index + 1}/"
                                f"{main_steps}"
                            ),
                            None,
                        )
                    )

                    return callback_kwargs


                (
                    prompt_kwargs,
                    prompt_meta,
                ) = self._prompt_conditioning_kwargs(
                    prompt,
                    negative_prompt,
                    stage="base_progress",
                    return_metadata=True,
                )

                events.put(
                    (
                        "prompt_meta",
                        1,
                        "Prompt analyzed",
                        prompt_meta,
                    )
                )

                image = self.pipe(
                    **prompt_kwargs,
                    width=internal_width,
                    height=internal_height,
                    num_inference_steps=main_steps,
                    guidance_scale=cfg,
                    generator=generator,
                    callback_on_step_end=diffusion_callback,
                ).images[0]


                # --------------------------------------------
                # Face Detailer
                # --------------------------------------------

                if face_detailer:

                    events.put(
                        (
                            "progress",
                            82,
                            "Face Detailer",
                            None,
                        )
                    )

                    actual_face_prompt = (
                        face_prompt.strip()
                        if face_prompt.strip()
                        else prompt
                    )

                    image = self.detail_regions(
                        image=image,
                        detector=self.face_detector,
                        prompt=actual_face_prompt,
                        negative_prompt=negative_prompt,
                        confidence=face_confidence,
                        strength=detail_strength,
                        steps=detail_steps,
                        cfg=cfg,
                        seed=seed,
                        padding=0.38,
                        max_regions=3,
                    )

                    events.put(
                        (
                            "progress",
                            88,
                            "Face Detailer complete",
                            None,
                        )
                    )


                # --------------------------------------------
                # Hand Detailer
                # --------------------------------------------

                if hand_detailer:

                    events.put(
                        (
                            "progress",
                            89,
                            "Hand Detailer",
                            None,
                        )
                    )

                    actual_hand_prompt = (
                        hand_prompt.strip()
                        if hand_prompt.strip()
                        else (
                            "realistic human hands, "
                            "five natural fingers, "
                            "correct hand anatomy, "
                            "natural skin texture"
                        )
                    )

                    image = self.detail_regions(
                        image=image,
                        detector=self.hand_detector,
                        prompt=actual_hand_prompt,
                        negative_prompt=negative_prompt,
                        confidence=hand_confidence,
                        strength=detail_strength,
                        steps=detail_steps,
                        cfg=cfg,
                        seed=int(seed) + 50000,
                        padding=0.45,
                        max_regions=4,
                    )

                    events.put(
                        (
                            "progress",
                            94,
                            "Hand Detailer complete",
                            None,
                        )
                    )


                # --------------------------------------------
                # Exact requested base resolution
                # --------------------------------------------

                if image.size != (
                    requested_width,
                    requested_height,
                ):

                    image = image.resize(
                        (
                            requested_width,
                            requested_height,
                        ),
                        Image.Resampling.LANCZOS,
                    )


                # --------------------------------------------
                # Custom NMKD upscale
                # --------------------------------------------

                if upscale_factor > 1.0:

                    events.put(
                        (
                            "progress",
                            95,
                            (
                                f"Upscaling "
                                f"{upscale_factor:g}x"
                            ),
                            None,
                        )
                    )

                    image = self.nmkd_upscale(
                        image,
                        upscale_factor,
                    )

                    events.put(
                        (
                            "progress",
                            98,
                            "Upscale complete",
                            None,
                        )
                    )
                # --------------------------------------------
                # Optional Hires Refine pass
                # --------------------------------------------
                if bool(hires_refine):
                    events.put(
                        (
                            "progress",
                            98,
                            (
                                "Hires refine "
                                f"{float(refine_strength):.2f}"
                            ),
                            None,
                        )
                    )
                    image = self.hires_refine(
                        image,
                        prompt,
                        negative_prompt,
                        refine_strength,
                        refine_steps,
                        cfg,
                        seed,
                    )
                events.put(
                    (
                        "progress",
                        99,
                        "Preparing PNG",
                        None,
                    )
                )

                buffer = io.BytesIO()

                image.save(
                    buffer,
                    format="PNG",
                    compress_level=1,
                )

                final_width, final_height = image.size

                payload = (
                    buffer.getvalue(),
                    int(seed),
                    final_width,
                    final_height,
                    internal_width,
                    internal_height,
                )

                del image

                gc.collect()
                torch.cuda.empty_cache()

                events.put(
                    (
                        "done",
                        100,
                        "Complete",
                        payload,
                    )
                )

            except Exception as exc:

                events.put(
                    (
                        "error",
                        0,
                        str(exc),
                        None,
                    )
                )

            finally:
                # Always strip this request's LoRA from the shared UNet/text
                # encoders (self.img2img shares them), whether the run succeeded,
                # failed, or failed half-way through load_lora_weights, so the next
                # request starts from the clean checkpoint. If even the unload
                # fails, the pipeline is marked dirty and _ensure_model reloads the
                # checkpoint from disk before the next generation (peft's
                # "adapter name already in use" can then never bite).
                if lora_state["loaded"]:
                    try:
                        self.pipe.unload_lora_weights()
                        print("JUGGERNAUT_LORA unloaded", flush=True)
                    except Exception as unload_error:  # noqa: BLE001
                        self._pipeline_dirty = True
                        print(f"JUGGERNAUT_LORA unload FAILED -> pipeline marked dirty, will reload: {unload_error!r}", flush=True)
                    finally:
                        gc.collect()
                        torch.cuda.empty_cache()


        thread = threading.Thread(
            target=run_generation,
            daemon=True,
        )

        # Guard FIRST, then start: from this instant until the worker has ended,
        # _ensure_model refuses any other request on this container (it checks
        # is_alive() and clears the guard itself once the thread is gone). Safety
        # therefore never depends on code running AFTER the join below — which
        # Modal's overall input timeout, or a cancellation, could interrupt.
        self._worker_busy = thread
        thread.start()


        try:
            while True:

                event = events.get()

                yield event

                if event[0] in (
                    "done",
                    "error",
                ):
                    break
        finally:
            # Do not let this input finish (normally OR via cancellation — Modal's
            # InputCancellation is a BaseException, hence `finally`) until the
            # worker's own `finally` has run: it unloads this request's LoRA or
            # marks the pipeline dirty. Otherwise the next input on this container
            # could observe the previous request's adapter on the shared
            # UNet/text encoders.
            #   * normal / error path: the worker has already emitted its terminal
            #     event, so only the unload remains → join returns in < 1 s.
            #   * cancellation mid-generation: the worker keeps generating (a
            #     daemon thread cannot be interrupted; this predates LoRA support)
            #     and we wait for it. If Modal's input timeout cuts this join short,
            #     _worker_busy (set before start) still points at the live thread,
            #     so the next request is refused until it really ends — no code
            #     after this line is required for that.
            thread.join()
            if not thread.is_alive() and getattr(self, "_worker_busy", None) is thread:
                self._worker_busy = None



# ============================================================
# WEB UI
# ============================================================

@app.function(
    image=web_image,
    cpu=0.5,
    memory=1024,
    min_containers=0,
    max_containers=1,
    scaledown_window=WEB_SCALEDOWN_SECONDS,
    timeout=3600,
    volumes={"/config": config_volume},
    secrets=[
        modal.Secret.from_name("gemini-api-key"),
    ],
)
@modal.concurrent(max_inputs=20)
@modal.asgi_app()
def web():

    import base64
    import io
    import random
    import secrets

    import gradio as gr

    from PIL import Image

    from fastapi import (
        FastAPI,
        Request,
    )

    from fastapi.responses import Response

    worker = Model()
    translator = BengaliTranslator()

    # Direct Gemini from this container (saves the translator container's
    # cold start, ≈8 s); the remote container (with opus-mt) is only used if
    # Gemini fails here.
    import os as _tr_os
    import time as _tr_time

    _gemini_local = GeminiCore(
        api_key=_tr_os.environ.get("GEMINI_API_KEY", ""),
        model=_tr_os.environ.get("GEMINI_MODEL", "gemini-3.6-flash"),
    )
    print(
        "APERTURE_TRANSLATE direct gemini: "
        f"{'on' if _gemini_local.gemini_key else 'OFF (no GEMINI_API_KEY in web container)'} "
        f"model={_gemini_local.gemini_model}",
        flush=True,
    )

    def _translate_fields_fast(prompt, negative_prompt, face_prompt, hand_prompt, style_hint=""):
        fields = {
            "prompt": prompt or "",
            "negative_prompt": negative_prompt or "",
            "face_prompt": face_prompt or "",
            "hand_prompt": hand_prompt or "",
        }
        if not any(_gemini_local._has_bengali(v) for v in fields.values()):
            return (
                fields["prompt"].strip(),
                fields["negative_prompt"].strip(),
                fields["face_prompt"].strip(),
                fields["hand_prompt"].strip(),
                "none (already English)",
            )
        if _gemini_local.gemini_key:
            started = _tr_time.monotonic()
            try:
                result = _gemini_local._translate_with_gemini(fields, style_hint)
                print(
                    "JUGGERNAUT_TRANSLATE engine=gemini-direct "
                    f"model={_gemini_local.gemini_model_used} "
                    f"seconds={_tr_time.monotonic() - started:.2f}",
                    flush=True,
                )
                return (
                    result["prompt"],
                    result["negative_prompt"],
                    result["face_prompt"],
                    result["hand_prompt"],
                    f"Gemini ({_gemini_local.gemini_model_used}) · direct · "
                    f"{_tr_time.monotonic() - started:.1f} s",
                )
            except Exception as error:  # noqa: BLE001
                print(
                    "JUGGERNAUT_TRANSLATE gemini-direct FAILED -> remote translator: "
                    f"{error!r}",
                    flush=True,
                )
        started = _tr_time.monotonic()
        remote = translator.translate_fields.remote(
            prompt, negative_prompt, face_prompt, hand_prompt, style_hint=style_hint
        )
        remote = tuple(remote)
        if len(remote) > 4:
            remote = remote[:4] + (
                f"{remote[4]} · remote container · {_tr_time.monotonic() - started:.1f} s",
            )
        return remote

    GPU_OPTIONS = {
        "L4 | 24 GB | $0.80/h": "L4",
        "A10 | 24 GB | $1.10/h": "A10",
        "L40S | 48 GB | $1.95/h": "L40S",
        "A100 40 GB | $2.10/h": "A100-40GB",
        "A100 80 GB | $2.50/h": "A100-80GB",
        "RTX PRO 6000 | 96 GB | $3.03/h": "RTX-PRO-6000",
        "H100 SXM5 | 80 GB | $3.95/h": "H100",
        "H200 SXM | 141 GB | $4.54/h": "H200",
        "B200 | 192 GB | $6.25/h": "B200",
        "T4 | 16 GB | $0.59/h | low VRAM": "T4",
    }


    # ========================================================
    # STREAM GENERATION
    # ========================================================

    def progress_html(
        current_image,
        total_images,
        percent,
        stage,
        prompt_status="",
    ):

        percent = max(
            0,
            min(100, int(percent)),
        )

        overall = (
            (
                (current_image - 1)
                + percent / 100.0
            )
            / total_images
            * 100.0
        )

        prompt_status_html = ""

        if prompt_status:
            prompt_status_html = (
                '<div style="font-size:13px;'
                'font-weight:500;'
                'margin:2px 0 7px 0;'
                'padding:6px 8px;'
                'border:1px solid var(--border-color-primary);'
                'border-radius:6px;">'
                f'{prompt_status}'
                '</div>'
            )

        return f"""
        {prompt_status_html}

        <div style="font-size:16px;font-weight:600;
                    margin:8px 0 5px 0;">
            Image {current_image}/{total_images}
            — {percent}%
            &nbsp; • &nbsp; {stage}
        </div>

        <progress
            value="{percent}"
            max="100"
            style="width:100%;height:20px;">
        </progress>

        <div style="font-size:13px;margin-top:4px;">
            Overall: {overall:.0f}%
        </div>
        """


    _originals_by_session = {}
    _ORIGINALS_MAX_SESSIONS = 50

    def _remember_originals(session_key, paths):
        """Record this session's original PNG paths and bound the store: keep the
        50 most recently active sessions; evict the oldest and delete its files
        under /tmp/juggernaut-originals so memory and ephemeral disk cannot grow
        without limit in a long-lived web container."""
        import os as _ro_os
        import shutil as _ro_shutil

        _originals_by_session.pop(session_key, None)   # move-to-end on update
        _originals_by_session[session_key] = list(paths)
        while len(_originals_by_session) > _ORIGINALS_MAX_SESSIONS:
            oldest = next(iter(_originals_by_session))
            _originals_by_session.pop(oldest, None)
            _ro_shutil.rmtree(
                _ro_os.path.join("/tmp/juggernaut-originals", oldest), ignore_errors=True,
            )
            print(f"APERTURE_ORIGINALS evicted session={oldest}", flush=True)

    # Per-session LoRA choice. The Generate click is a baseline-locked handler
    # (its input count is checked by tools/ui_build_test.py), so the LoRA
    # controls store their values here via their own change handlers and
    # generate_stream reads them back through request.session_hash.
    _lora_by_session = {}

    def _lora_session_key(request):
        # NOTE: web() already defines a zero-argument `_session_key()` (HMAC key for
        # the auth cookie) further down; a nested def with that name would shadow
        # this one at call time. Keep this helper's name unique.
        import re as _lk_re
        raw = (getattr(request, "session_hash", None) if request is not None else None) or "no-session"
        return _lk_re.sub(r"[^A-Za-z0-9_.-]+", "_", raw)[:96]

    def set_session_lora(lora_name, lora_strength, request: gr.Request):
        key = _lora_session_key(request)
        name = (lora_name or "").strip()
        if name and name != "None":
            _lora_by_session[key] = (name, 0.8 if lora_strength is None else float(lora_strength))
        else:
            _lora_by_session.pop(key, None)
        if len(_lora_by_session) > 500:  # bounded: drop oldest
            for old in list(_lora_by_session)[:-500]:
                _lora_by_session.pop(old, None)
        return None

    def refresh_lora_choices():
        """Page-open hook: list active LoRAs (registry may change without redeploy)."""
        names = ["None"] + sorted(load_lora_registry(reload_volume=True).keys())
        return gr.update(choices=names, value="None")


    # ----------------------------------------------------
    # INPAINT (shares translator, realism preset, gallery)
    # ----------------------------------------------------

    INPAINT_REALISM_POS = (
        "RAW photo, natural skin texture with visible pores, "
        "realistic lighting, subtle film grain, shot on a full-frame camera, "
        "sharp focus, no retouching"
    )
    INPAINT_REALISM_NEG = (
        "cgi, 3d render, cartoon, illustration, painting, anime, "
        "plastic skin, waxy skin, airbrushed, oversmoothed, oversaturated, "
        "doll-like, blurry, lowres, watermark, text"
    )
    INPAINT_GEMINI_HINT = (
        "This prompt describes ONLY the masked region of an existing photo "
        "that will be repainted (inpainting). Translate and describe the "
        "new content of that region concretely (subject, colour, material, "
        "lighting matching a real photo). Do NOT add generic quality tags."
    )

    def _dedupe_phrases_web(text):
        seen = set()
        kept = []
        for part in (text or "").split(","):
            phrase = " ".join(part.split())
            key = phrase.lower().strip(" .")
            if not key or key in seen:
                continue
            seen.add(key)
            kept.append(phrase)
        return ", ".join(kept)

    def _mask_from_editor(editor_value):
        """ImageEditor value -> (background RGB, mask L) or raises gr.Error."""
        from PIL import ImageChops

        if not isinstance(editor_value, dict):
            raise gr.Error("Add an image to Inpaint first (upload one, or send a gallery image).")
        background = editor_value.get("background")
        if background is None:
            raise gr.Error("Add an image to Inpaint first (upload one, or send a gallery image).")
        background = background.convert("RGB")
        mask = Image.new("L", background.size, 0)
        layer_count = 0
        for layer in editor_value.get("layers") or []:
            if layer is None:
                continue
            layer_count += 1
            layer = layer.convert("RGBA")
            if layer.size != background.size:
                layer = layer.resize(background.size, Image.Resampling.NEAREST)
            alpha = layer.split()[-1]
            mask = ImageChops.lighter(mask, alpha)
        mask = mask.point(lambda v: 255 if v > 32 else 0)

        # Fallback: some clients deliver strokes only in the composite.
        # Anything painted differs from the background -> mask.
        composite = editor_value.get("composite")
        if mask.getbbox() is None and composite is not None:
            composite = composite.convert("RGB")
            if composite.size != background.size:
                composite = composite.resize(background.size, Image.Resampling.NEAREST)
            diff = ImageChops.difference(composite, background).convert("L")
            mask = diff.point(lambda v: 255 if v > 24 else 0)
            print(
                "JUGGERNAUT_INPAINT mask from composite diff "
                f"(layers={layer_count}) bbox={mask.getbbox()}",
                flush=True,
            )
        else:
            print(
                f"JUGGERNAUT_INPAINT mask from layers={layer_count} bbox={mask.getbbox()}",
                flush=True,
            )
        if mask.getbbox() is None:
            raise gr.Error("Paint the area you want to change with the brush first.")
        return background, mask

    INPAINT_EDITOR_MAX_SIDE = 1536
    # Largest frame the editor can produce: INPAINT_EDITOR_MAX_SIDE squared,
    # plus a small margin. Keep these two in step - a cap below
    # INPAINT_EDITOR_MAX_SIDE ** 2 rejects images the editor happily accepts.
    INPAINT_MAX_PIXELS = 2_400_000

    def _shrink_for_editor(img):
        img = img.convert("RGB")
        if max(img.size) > INPAINT_EDITOR_MAX_SIDE:
            img = img.copy()
            img.thumbnail(
                (INPAINT_EDITOR_MAX_SIDE, INPAINT_EDITOR_MAX_SIDE),
                Image.Resampling.LANCZOS,
            )
        return img

    def shrink_editor_value(editor_value):
        """On upload/paste: downscale huge phone photos so the canvas stays
        light and the later submit payload (image + mask layers) is small."""
        if not isinstance(editor_value, dict) or editor_value.get("background") is None:
            return gr.skip()
        bg = editor_value["background"]
        if max(bg.size) <= INPAINT_EDITOR_MAX_SIDE:
            return gr.skip()
        small = _shrink_for_editor(bg)
        print(f"JUGGERNAUT_INPAINT editor image shrunk {bg.size} -> {small.size}", flush=True)
        return {"background": small, "layers": [], "composite": small}

    def send_original_to_inpaint(file_value):
        path = None
        if isinstance(file_value, str):
            path = file_value
        elif isinstance(file_value, dict):
            path = file_value.get("path") or file_value.get("name")
        elif file_value is not None:
            path = getattr(file_value, "name", None) or getattr(file_value, "path", None)
        if not path:
            raise gr.Error("Select an image in the gallery above first.")
        img = _shrink_for_editor(Image.open(path))
        return {"background": img, "layers": [], "composite": img}

    def inpaint_stream(
        editor_value,
        inpaint_prompt,
        inpaint_negative,
        inpaint_strength,
        inpaint_blur,
        inpaint_padding,
        inpaint_steps,
        inpaint_cfg,
        inpaint_seed,
        inpaint_count,
        inpaint_refine,
        inpaint_refine_strength,
        gpu_choice,
        sampler,
        auto_translate,
        realism_preset,
        model_choice,
        request: gr.Request,
    ):
        import os as _ip_os
        import re as _ip_re
        import time as _ip_time

        started = _ip_time.monotonic()

        def _out(g, i, p, result=None):
            # main gallery, settings text, main progress, local progress, local result
            return (g, i, p, p)

        background, mask = _mask_from_editor(editor_value)

        # Server-side size guard (mirrors the Generate tab). The editor shrinks
        # uploads client-side, but a large image sent programmatically or through
        # a stale editor value would otherwise reach the GPU and can OOM a 16–24 GB
        # card at strength 1.0.
        bg_w, bg_h = background.size
        if bg_w < 256 or bg_w > 1536 or bg_h < 256 or bg_h > 1536:
            raise gr.Error(
                f"Inpaint image must be between 256 and 1536 px per side (got {bg_w}x{bg_h}). "
                "Send it to Inpaint from the gallery or upload a smaller image."
            )
        # Budget matches what the editor itself can hand over: it shrinks only by
        # the LONG side (INPAINT_EDITOR_MAX_SIDE), so a square photo arrives as
        # 1536x1536 = 2.36 MP and a 4:5 phone portrait as 1228x1536 = 1.89 MP.
        # A 1.8 MP cap rejected both with no way for the user to fix it from the
        # UI. Raising it cannot increase GPU memory: inpainting always crops to
        # the mask and rescales that crop to at most 1024x1024 before the
        # pipeline sees it, so the work size is unchanged - only PIL's CPU-side
        # crop/composite of the full frame grows, and 1536x1536 RGB is ~7 MB.
        if bg_w * bg_h > INPAINT_MAX_PIXELS:
            raise gr.Error(
                f"Keep the inpaint image within "
                f"{INPAINT_MAX_PIXELS / 1e6:.1f} megapixels (got {bg_w}x{bg_h})."
            )

        if not (inpaint_prompt or "").strip():
            raise gr.Error("Please enter an Inpaint Prompt.")
        if gpu_choice not in GPU_OPTIONS:
            raise gr.Error("Invalid GPU selection.")

        count = int(inpaint_count or 1)
        base_seed = int(inpaint_seed if inpaint_seed is not None else -1)
        if base_seed < 0:
            base_seed = random.randint(0, 2_000_000_000)

        # ---- translation (same engine as txt2img) ----
        def _has_bn(text):
            return any("ঀ" <= ch <= "৿" for ch in (text or ""))

        eff_prompt = (inpaint_prompt or "").strip()
        eff_negative = (inpaint_negative or "").strip()
        info = ""
        translator_engine = ""
        if bool(auto_translate) and (_has_bn(eff_prompt) or _has_bn(eff_negative)):
            yield _out(
                gr.skip(),
                "Translating Bangla prompt...",
                progress_html(1, count, 0, "Bangla → English"),
            )
            _tr = _translate_fields_fast(
                eff_prompt,
                eff_negative,
                "",
                "",
                style_hint=(INPAINT_GEMINI_HINT if realism_preset else ""),
            )
            eff_prompt, eff_negative, _f, _h = _tr[:4]
            translator_engine = _tr[4] if len(_tr) > 4 else "unknown"

        if bool(realism_preset):
            eff_prompt = eff_prompt.rstrip(" .,;")
            eff_negative = eff_negative.rstrip(" .,;")
            if INPAINT_REALISM_POS.split(",")[0] not in eff_prompt:
                eff_prompt = f"{eff_prompt}, {INPAINT_REALISM_POS}" if eff_prompt else INPAINT_REALISM_POS
            if "plastic skin" not in eff_negative:
                eff_negative = f"{eff_negative}, {INPAINT_REALISM_NEG}" if eff_negative else INPAINT_REALISM_NEG
            eff_prompt = _dedupe_phrases_web(eff_prompt)
            eff_negative = _dedupe_phrases_web(eff_negative)

        info = (
            "Inpaint Prompt Used:\n"
            f"{eff_prompt}"
            + (f"\n\nInpaint Negative Prompt:\n{eff_negative}" if eff_negative else "")
            + (f"\n\nTranslator: {translator_engine}" if translator_engine else "")
        )
        yield _out(gr.skip(), info, progress_html(1, count, 0, "Preparing"))

        # ---- encode inputs once ----
        img_buf = io.BytesIO()
        background.save(img_buf, format="PNG", compress_level=1)
        mask_buf = io.BytesIO()
        mask.save(mask_buf, format="PNG", compress_level=1)
        image_png = img_buf.getvalue()
        mask_png = mask_buf.getvalue()

        selected_gpu = GPU_OPTIONS[gpu_choice]
        SelectedModel = Model.with_options(
            gpu=selected_gpu,
            max_containers=1,
            scaledown_window=GPU_SCALEDOWN_SECONDS,
        )
        worker_sel = SelectedModel()

        session_hash = (
            getattr(request, "session_hash", None) if request is not None else None
        ) or "no-session"
        safe_session = _ip_re.sub(r"[^A-Za-z0-9_.-]+", "_", session_hash)[:96]
        download_dir = _ip_os.path.join("/tmp/juggernaut-originals", safe_session)
        _ip_os.makedirs(download_dir, exist_ok=True)

        gallery_items = []
        download_paths = []
        seeds = []
        times = []

        for index in range(count):
            current_seed = base_seed + index
            t_img = _ip_time.monotonic()
            payload = None
            for event in worker_sel.inpaint_one_progress.remote_gen(
                image_png,
                mask_png,
                eff_prompt,
                eff_negative,
                sampler,
                int(inpaint_steps),
                float(inpaint_cfg),
                float(inpaint_strength),
                float(inpaint_blur),
                int(inpaint_padding),
                current_seed,
                True,
                bool(inpaint_refine),
                float(inpaint_refine_strength),
                12,
                str(model_choice or DEFAULT_MODEL_NAME),
            ):
                kind, percent, stage = event[0], event[1], event[2]
                if kind == "error":
                    raise gr.Error(f"Inpaint failed: {stage}")
                if kind == "done":
                    payload = event[3]
                    break
                yield _out(
                    gr.skip(),
                    info,
                    progress_html(index + 1, count, percent, stage),
                )

            png_bytes, used_seed, out_w, out_h = payload[0], payload[1], payload[2], payload[3]
            times.append(_ip_time.monotonic() - t_img)

            original_name = f"inpaint_seed-{used_seed}_{out_w}x{out_h}.png"
            original_path = _ip_os.path.join(download_dir, original_name)
            with open(original_path + ".tmp", "wb") as f:
                f.write(png_bytes)
            _ip_os.replace(original_path + ".tmp", original_path)
            download_paths.append(original_path)
            _remember_originals(safe_session, download_paths)

            result_img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
            gallery_media = result_img
            if max(out_w, out_h) > 1280 or (out_w * out_h) > 1500000:
                preview = result_img.copy()
                preview.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
                preview_path = _ip_os.path.join(
                    download_dir, f"preview_inpaint_seed-{used_seed}_{out_w}x{out_h}.webp"
                )
                preview.save(preview_path, format="WEBP", quality=82, method=4)
                gallery_media = preview_path

            seeds.append(str(used_seed))
            gallery_items.append(
                (
                    gallery_media,
                    f"Inpaint | Seed: {used_seed} | {model_choice} | {out_w}x{out_h} | {times[-1]:.1f}s",
                )
            )
            yield _out(
                gallery_items,
                info,
                progress_html(index + 1, count, 100, "Complete"),
                original_path,
            )

        total = _ip_time.monotonic() - started
        info += (
            "\n\n"
            f"Inpaint | Model: {model_choice} | GPU: {gpu_choice} | Seeds: {', '.join(seeds)} | "
            f"Strength: {float(inpaint_strength):.2f} | Blur: {int(inpaint_blur)} | Padding: {int(inpaint_padding)} | "
            f"Steps: {int(inpaint_steps)} | CFG: {float(inpaint_cfg):g}"
            + (f" | Refine: {float(inpaint_refine_strength):.2f}" if inpaint_refine else "")
            + f"\nImage Times: {', '.join(f'{t:.1f}s' for t in times)} | Total elapsed: {total:.1f}s"
        )
        yield _out(gallery_items, info, progress_html(count, count, 100, "Complete"), download_paths[-1])

    def generate_stream(
        prompt,
        negative_prompt,
        mode,
        gpu_choice,
        sampler,
        auto_translate,
        width,
        height,
        main_steps,
        cfg,
        upscale_factor,
        detail_steps,
        seed,
        image_count,
        face_detailer,
        face_prompt,
        face_confidence,
        hand_detailer,
        hand_prompt,
        hand_confidence,
        detail_strength,
        hires_refine,
        refine_strength,
        refine_steps,
        realism_preset,
        use_fixed_vae,
        model_choice,
        request: gr.Request,
    ):

        # ----------------------------------------------------
        # REQUEST TIMING / TELEMETRY
        # ----------------------------------------------------
        import time as _timing_time

        _timing_request_started = _timing_time.monotonic()
        _timing_translation_seconds = 0.0
        _timing_warmup_seconds = 0.0
        _timing_image_times = []

        def _timing_stage_bucket(stage):
            """Normalize changing progress labels into major stages."""
            text = str(stage or "").strip().lower()

            if "diffusion" in text:
                return "Diffusion"

            if "face" in text:
                return "Face Detailer"

            if "hand" in text:
                return "Hand Detailer"

            if "upscale" in text:
                return "Upscale"

            if "png" in text:
                return "PNG"

            if "prepar" in text:
                return "Preparation"

            return str(stage or "Other").strip() or "Other"

        if not prompt or not prompt.strip():
            raise gr.Error("Please enter a prompt.")

        width = int(round(float(width)))
        height = int(round(float(height)))

        main_steps = int(
            round(float(main_steps))
        )

        detail_steps = int(
            round(float(detail_steps))
        )

        cfg = float(cfg)
        upscale_factor = float(upscale_factor)

        if (
            width < 256
            or width > 1536
            or height < 256
            or height > 1536
        ):
            raise gr.Error(
                "Width and Height must be between 256 and 1536."
            )

        if width * height > 1800000:
            raise gr.Error(
                "Keep the base resolution within "
                "1.8 megapixels."
            )

        if not 1 <= main_steps <= 100:
            raise gr.Error(
                "Main Steps must be between 1 and 100."
            )

        if not 1 <= detail_steps <= 50:
            raise gr.Error(
                "Detailer Steps must be between 1 and 50."
            )

        if not 1.0 <= cfg <= 15.0:
            raise gr.Error(
                "CFG must be between 1.0 and 15.0."
            )

        if not 1.0 <= upscale_factor <= 4.0:
            raise gr.Error(
                "Upscale must be between 1.0x and 4.0x."
            )

        count = int(image_count)

        base_seed = int(seed)

        if base_seed < 0:
            base_seed = random.randint(
                0,
                2_000_000_000,
            )

        if gpu_choice not in GPU_OPTIONS:
            raise gr.Error("Invalid GPU selection.")

        selected_gpu = GPU_OPTIONS[gpu_choice]

        # Each GPU type has its own independently scaling pool.
        SelectedModel = Model.with_options(
            gpu=selected_gpu,
            max_containers=1,
            scaledown_window=GPU_SCALEDOWN_SECONDS,
        )

        selected_worker = SelectedModel()

        # Optional LoRA chosen in Settings for this session (see _lora_by_session).
        _lora_sel_name, _lora_sel_path, _lora_sel_strength = "", "", 0.8
        _lora_sel = _lora_by_session.get(_lora_session_key(request))
        if _lora_sel:
            _lora_sel_name, _lora_sel_strength = _lora_sel[0], float(_lora_sel[1])
            _lora_sel_path = load_lora_registry().get(_lora_sel_name, "")
            if not _lora_sel_path:
                print(f"APERTURE_LORA selected but no longer active: {_lora_sel_name!r}; generating without it", flush=True)
                _lora_sel_name = ""

        gallery_items = []
        download_paths = []
        seeds = []
        generation_info = ""
        prompt_status = ""
        _prompt_info_block = ""

        REALISM_POS = (
            "RAW photo, natural skin texture with visible pores, realistic lighting, subtle film grain, shot on a full-frame camera, sharp focus, no retouching"
        )
        REALISM_GEMINI_HINT = (
            "A realism preset will be appended automatically to the "
            "prompt (RAW photo, natural skin texture with visible pores, "
            "realistic lighting, subtle film grain, full-frame camera, "
            "sharp focus). Therefore do NOT add generic quality tags such "
            "as photorealistic, highly detailed, sharp focus, 8k, "
            "masterpiece, ultra realistic, film grain, skin pores. "
            "Only translate and describe the concrete subject, scene, "
            "clothing, lighting direction/colour, time of day, camera "
            "angle and lens in plain photographic terms."
        )

        def _dedupe_phrases(text):
            """Drop repeated comma-separated phrases (case-insensitive)."""
            seen = set()
            kept = []
            for part in (text or "").split(","):
                phrase = " ".join(part.split())
                key = phrase.lower().strip(" .")
                if not key or key in seen:
                    continue
                seen.add(key)
                kept.append(phrase)
            return ", ".join(kept)

        REALISM_NEG = (
            "cgi, 3d render, cartoon, illustration, painting, anime, plastic skin, waxy skin, airbrushed, oversmoothed, oversaturated, doll-like, blurry, lowres, watermark, text"
        )

        # ----------------------------------------------------
        # AUTOMATIC BENGALI -> ENGLISH TRANSLATION
        # ----------------------------------------------------

        effective_prompt = prompt
        effective_negative_prompt = (
            negative_prompt or ""
        )

        def _apply_realism_preset(pos_text, neg_text):
            if not realism_preset:
                return pos_text, neg_text
            pos_text = (pos_text or "").strip().rstrip(" .,;")
            neg_text = (neg_text or "").strip().rstrip(" .,;")
            if REALISM_POS.split(",")[0] not in pos_text:
                pos_text = (
                    f"{pos_text}, {REALISM_POS}" if pos_text else REALISM_POS
                )
            if "plastic skin" not in neg_text:
                neg_text = (
                    f"{neg_text}, {REALISM_NEG}" if neg_text else REALISM_NEG
                )
            return _dedupe_phrases(pos_text), _dedupe_phrases(neg_text)

        effective_face_prompt = (
            face_prompt or ""
        )

        effective_hand_prompt = (
            hand_prompt or ""
        )


        def _contains_bengali(text):

            if not text:
                return False

            return any(
                "\u0980" <= ch <= "\u09ff"
                for ch in text
            )


        needs_translation = (
            bool(auto_translate)
            and (
                _contains_bengali(prompt)
                or _contains_bengali(
                    negative_prompt
                )
                or _contains_bengali(
                    face_prompt
                )
                or _contains_bengali(
                    hand_prompt
                )
            )
        )


        if needs_translation:

            _timing_translation_started = (
                _timing_time.monotonic()
            )

            yield (
                gr.skip(),
                "Translating Bangla prompt...",
                progress_html(
                    1,
                    count,
                    0,
                    "Bangla → English",
                ),
            )

            _translation_result = _translate_fields_fast(
                prompt,
                negative_prompt or "",
                face_prompt or "",
                hand_prompt or "",
                style_hint=(
                    REALISM_GEMINI_HINT if realism_preset else ""
                ),
            )
            (
                effective_prompt,
                effective_negative_prompt,
                effective_face_prompt,
                effective_hand_prompt,
            ) = _translation_result[:4]
            translator_engine = (
                _translation_result[4]
                if len(_translation_result) > 4
                else "unknown"
            )

            _timing_translation_seconds = (
                _timing_time.monotonic()
                - _timing_translation_started
            )

            print(
                "JUGGERNAUT_TIMING "
                f"translation={_timing_translation_seconds:.3f}s"
            )

            generation_info = (
                "English Prompt Used:\n"
                f"{effective_prompt}"
            )

            if effective_negative_prompt:

                generation_info += (
                    "\n\nEnglish Negative Prompt:\n"
                    f"{effective_negative_prompt}"
                )

            generation_info += f"\n\nTranslator: {translator_engine}"

            yield (
                gr.skip(),
                generation_info,
                progress_html(
                    1,
                    count,
                    0,
                    "Translation complete",
                ),
            )

        # ----------------------------------------------------
        # GPU COLD-START KEEPALIVE
        # ----------------------------------------------------
        # @modal.enter() may take a while for a newly selected
        # GPU pool. Keep sending UI updates so mobile Gradio
        # does not sit silent while the GPU/model is starting.

        import queue as _queue
        import threading as _threading
        import time as _time

        _warmup_result = _queue.Queue()

        def _warm_gpu():
            try:
                selected_worker.ready.remote()
                _warmup_result.put(("ok", None))
            except BaseException as exc:
                _warmup_result.put(
                    ("error", f"{type(exc).__name__}: {exc}")
                )

        print(
            f"Selected GPU: {gpu_choice} -> {selected_gpu}"
        )

        _thread = _threading.Thread(
            target=_warm_gpu,
            daemon=False,
        )

        _thread.start()

        _started = _time.monotonic()

        # Immediate response to browser.
        yield (
            gr.skip(),
            generation_info,
            progress_html(
                1,
                count,
                0,
                f"Starting {gpu_choice}",
            ),
        )

        while _thread.is_alive():

            elapsed = int(
                _time.monotonic() - _started
            )

            yield (
                gr.skip(),
                generation_info,
                progress_html(
                    1,
                    count,
                    0,
                    f"Starting {gpu_choice} • {elapsed}s",
                ),
            )

            _time.sleep(2)

        _thread.join()

        status, message = _warmup_result.get()

        if status != "ok":
            raise gr.Error(
                f"{gpu_choice} failed to start: {message}"
            )

        _timing_warmup_seconds = (
            _timing_time.monotonic() - _started
        )

        print(
            "JUGGERNAUT_TIMING "
            f"gpu={gpu_choice!r} "
            f"warmup={_timing_warmup_seconds:.3f}s"
        )

        yield (
            gr.skip(),
            generation_info,
            progress_html(
                1,
                count,
                0,
                f"{gpu_choice} ready",
            ),
        )


        for index in range(count):

            image_number = index + 1
            current_seed = base_seed + index

            _timing_image_started = _timing_time.monotonic()
            _timing_stage_started = _timing_image_started
            _timing_current_stage = None
            _timing_stage_durations = {}

            yield (
                gr.skip(),
                generation_info,
                progress_html(
                    image_number,
                    count,
                    0,
                    "Starting",
                ),
            )


            (
                effective_prompt,
                effective_negative_prompt,
            ) = _apply_realism_preset(
                effective_prompt,
                effective_negative_prompt,
            )
            if realism_preset and "Final Prompt Used" not in generation_info:
                generation_info = (
                    "Final Prompt Used (with Realism preset):\n"
                    f"{effective_prompt}"
                    "\n\nFinal Negative Prompt:\n"
                    f"{effective_negative_prompt}"
                )
            # Keep the prompt block so the final settings text can include it.
            if not _prompt_info_block and "Prompt Used" in generation_info:
                _prompt_info_block = generation_info

            for event in (
                selected_worker.generate_one_progress.remote_gen(
                    effective_prompt,
                    effective_negative_prompt,
                    mode,
                    sampler,
                    width,
                    height,
                    main_steps,
                    cfg,
                    upscale_factor,
                    detail_steps,
                    current_seed,
                    bool(face_detailer),
                    effective_face_prompt,
                    float(face_confidence),
                    bool(hand_detailer),
                    effective_hand_prompt,
                    float(hand_confidence),
                    float(detail_strength),
                    bool(hires_refine),
                    float(refine_strength),
                    int(refine_steps),
                    bool(use_fixed_vae),
                    str(model_choice or DEFAULT_MODEL_NAME),
                    lora_path=_lora_sel_path,
                    lora_strength=_lora_sel_strength,
                )
            ):

                kind = event[0]
                percent = event[1]
                stage = event[2]


                if kind == "prompt_meta":

                    meta = event[3] or {}

                    p1 = int(
                        meta.get(
                            "positive_tokens_1",
                            0,
                        )
                    )
                    p2 = int(
                        meta.get(
                            "positive_tokens_2",
                            0,
                        )
                    )

                    n1 = int(
                        meta.get(
                            "negative_tokens_1",
                            0,
                        )
                    )
                    n2 = int(
                        meta.get(
                            "negative_tokens_2",
                            0,
                        )
                    )

                    positive_text = (
                        str(p1)
                        if p1 == p2
                        else f"{p1}/{p2}"
                    )

                    negative_text = (
                        str(n1)
                        if n1 == n2
                        else f"{n1}/{n2}"
                    )

                    is_long = bool(
                        meta.get(
                            "long_prompt",
                            False,
                        )
                    )

                    is_weighted = bool(
                        meta.get(
                            "weighted_syntax",
                            False,
                        )
                    )

                    if is_long and is_weighted:
                        encoding_label = (
                            "Long + Weighted"
                        )

                    elif is_long:
                        encoding_label = "Long"

                    elif is_weighted:
                        encoding_label = "Weighted"

                    else:
                        encoding_label = "Native"

                    chunks = max(
                        1,
                        int(
                            meta.get(
                                "chunks",
                                1,
                            )
                        ),
                    )

                    chunk_word = (
                        "chunk"
                        if chunks == 1
                        else "chunks"
                    )

                    prompt_status = (
                        f"Prompt: {positive_text} tokens"
                        " • "
                        f"Negative: {negative_text} tokens"
                        " • "
                        f"Encoding: {encoding_label}"
                    )

                    if (
                        meta.get("mode")
                        == "long_weighted"
                    ):
                        prompt_status += (
                            " • "
                            f"{chunks} embedding "
                            f"{chunk_word}"
                        )

                    yield (
                        gr.skip(),
                        generation_info,
                        progress_html(
                            image_number,
                            count,
                            percent,
                            stage,
                            prompt_status,
                        ),
                    )

                    continue


                if kind == "progress":

                    _timing_new_stage = (
                        _timing_stage_bucket(stage)
                    )

                    if (
                        _timing_new_stage
                        != _timing_current_stage
                    ):
                        _timing_now = (
                            _timing_time.monotonic()
                        )

                        if _timing_current_stage is not None:
                            _timing_stage_durations[
                                _timing_current_stage
                            ] = (
                                _timing_stage_durations.get(
                                    _timing_current_stage,
                                    0.0,
                                )
                                + (
                                    _timing_now
                                    - _timing_stage_started
                                )
                            )

                        _timing_current_stage = (
                            _timing_new_stage
                        )
                        _timing_stage_started = _timing_now

                    yield (
                        gr.skip(),
                        generation_info,
                        progress_html(
                            image_number,
                            count,
                            percent,
                            stage,
                            prompt_status,
                        ),
                    )


                elif kind == "error":

                    raise gr.Error(
                        f"Generation failed: {stage}"
                    )


                elif kind == "done":

                    _timing_done = _timing_time.monotonic()

                    if _timing_current_stage is not None:
                        _timing_stage_durations[
                            _timing_current_stage
                        ] = (
                            _timing_stage_durations.get(
                                _timing_current_stage,
                                0.0,
                            )
                            + (
                                _timing_done
                                - _timing_stage_started
                            )
                        )

                    _timing_image_seconds = (
                        _timing_done
                        - _timing_image_started
                    )

                    _timing_image_times.append(
                        _timing_image_seconds
                    )

                    (
                        png_bytes,
                        used_seed,
                        out_width,
                        out_height,
                        internal_width,
                        internal_height,
                    ) = event[3]

                    image = Image.open(
                        io.BytesIO(png_bytes)
                    ).convert("RGB")

                    # ----------------------------------------
                    # ORIGINAL PNG + LIGHTWEIGHT LARGE PREVIEW
                    # ----------------------------------------

                    import os as _ui_os
                    import re as _ui_re

                    _session_hash = (
                        getattr(request, "session_hash", None)
                        if request is not None
                        else None
                    ) or "no-session"

                    _safe_session = _ui_re.sub(
                        r"[^A-Za-z0-9_.-]+",
                        "_",
                        _session_hash,
                    )[:96]

                    _download_dir = _ui_os.path.join(
                        "/tmp/juggernaut-originals",
                        _safe_session,
                    )

                    _ui_os.makedirs(
                        _download_dir,
                        exist_ok=True,
                    )

                    _original_name = (
                        f"juggernaut_seed-{used_seed}_"
                        f"{out_width}x{out_height}.png"
                    )

                    _original_path = _ui_os.path.join(
                        _download_dir,
                        _original_name,
                    )

                    _original_tmp = _original_path + ".tmp"

                    with open(_original_tmp, "wb") as _f:
                        _f.write(png_bytes)

                    _ui_os.replace(
                        _original_tmp,
                        _original_path,
                    )

                    download_paths.append(
                        _original_path
                    )

                    _remember_originals(_safe_session, download_paths)

                    gallery_media = image

                    _large_preview = (
                        max(out_width, out_height) > 1280
                        or (out_width * out_height) > 1500000
                    )

                    if _large_preview:

                        _preview = image.copy()

                        _preview.thumbnail(
                            (1280, 1280),
                            Image.Resampling.LANCZOS,
                        )

                        _preview_name = (
                            f"preview_seed-{used_seed}_"
                            f"{out_width}x{out_height}.webp"
                        )

                        _preview_path = _ui_os.path.join(
                            _download_dir,
                            _preview_name,
                        )

                        _preview.save(
                            _preview_path,
                            format="WEBP",
                            quality=82,
                            method=4,
                        )

                        gallery_media = _preview_path

                        print(
                            "JUGGERNAUT_PREVIEW "
                            f"seed={used_seed} "
                            f"original_bytes={len(png_bytes)} "
                            f"preview_bytes="
                            f"{_ui_os.path.getsize(_preview_path)} "
                            f"preview={_preview.size[0]}x"
                            f"{_preview.size[1]}",
                            flush=True,
                        )

                        _preview.close()

                    gallery_items.append(
                        (
                            gallery_media,
                            (
                                f"Seed: {used_seed} | "
                                f"{model_choice} | "
                                f"{mode} | "
                                f"{out_width}x{out_height} | "
                                f"{_timing_image_seconds:.1f}s"
                            ),
                        )
                    )

                    seeds.append(
                        str(used_seed)
                    )

                    generation_info = (
                        (
                            _prompt_info_block + "\n\n"
                            if _prompt_info_block
                            else ""
                        )
                        + f"Model: {model_choice} | "
                        f"GPU: {gpu_choice} | "
                        f"Seeds: {', '.join(seeds)} | "
                        f"Base: {width}x{height} | "
                        f"Steps: {main_steps} | "
                        f"CFG: {cfg:g} | "
                        f"Upscale: {upscale_factor:g}x | "
                        + (
                            f"Refine: {float(refine_strength):.2f}/{int(refine_steps)} | "
                            if hires_refine
                            else ""
                        )
                        + ("Realism preset | " if realism_preset else "")
                        + ("VAE fp16-fix | " if use_fixed_vae else "")
                        + (f"LoRA: {_lora_sel_name} @ {_lora_sel_strength:.2f} | " if _lora_sel_path else "")
                        +
                        f"Final: {out_width}x{out_height}"
                    )

                    _timing_total_seconds = (
                        _timing_time.monotonic()
                        - _timing_request_started
                    )

                    _timing_times_text = ", ".join(
                        f"{seconds:.1f}s"
                        for seconds in _timing_image_times
                    )

                    generation_info += (
                        "\nImage Times: "
                        f"{_timing_times_text}"
                        " | GPU Warm-up: "
                        f"{_timing_warmup_seconds:.1f}s"
                    )

                    if _timing_translation_seconds > 0:
                        generation_info += (
                            " | Translation: "
                            f"{_timing_translation_seconds:.1f}s"
                        )

                    generation_info += (
                        " | Total elapsed: "
                        f"{_timing_total_seconds:.1f}s"
                    )

                    _timing_stage_text = ", ".join(
                        (
                            f"{name}="
                            f"{seconds:.3f}s"
                        )
                        for name, seconds
                        in _timing_stage_durations.items()
                    )

                    print(
                        "JUGGERNAUT_TIMING "
                        f"image={image_number}/{count} "
                        f"seed={used_seed} "
                        f"total={_timing_image_seconds:.3f}s "
                        f"stages=[{_timing_stage_text}]"
                    )

                    yield (
                        gallery_items,
                        generation_info,
                        progress_html(
                            image_number,
                            count,
                            100,
                            "Complete",
                            prompt_status,
                        ),
                    )


    # ========================================================
    # GRADIO UI
    # ========================================================

    PRESETS = {

        "Fast": {
            "width": 768,
            "height": 1024,
            "steps": 20,
            "cfg": 3.5,
            "upscale": 1.0,
            "detail_steps": 8,
            "hires_refine": False,
            "realism_preset": False,
        },

        "Highest Quality": {
            "width": 832,
            "height": 1216,
            "steps": 34,
            "cfg": 3.5,
            "upscale": 1.5,
            "detail_steps": 12,
            "hires_refine": False,
            "realism_preset": False,
        },

        # Highest Quality + Hires Refine (texture re-render after upscale)
        # + Realism prompt preset (RAW-photo look). ~45 s per image on L4.
        "Ultra Realistic": {
            "width": 832,
            "height": 1216,
            "steps": 34,
            "cfg": 3.5,
            "upscale": 1.5,
            "detail_steps": 12,
            "hires_refine": True,
            "realism_preset": True,
        },
    }


    def apply_preset(selected_mode, previous_mode, current_hires, current_realism):

        preset = PRESETS[selected_mode]

        # Duplicate / no-op event (same mode again): change nothing. Gradio's Radio
        # may fire `change` twice per click and the second call carries stale
        # checkbox values, so returning them would undo the first call.
        if previous_mode == selected_mode:
            return tuple([gr.update()] * 8) + (selected_mode,)

        # Realism Preset / Hires Refine: only "Ultra Realistic" forces them on.
        # Leaving Ultra undoes that force; any other switch keeps the user's choice.
        if selected_mode == "Ultra Realistic":
            hires_value, realism_value = True, True
        elif previous_mode == "Ultra Realistic":
            hires_value, realism_value = preset["hires_refine"], preset["realism_preset"]
        else:
            hires_value, realism_value = bool(current_hires), bool(current_realism)

        return (
            preset["width"],
            preset["height"],
            preset["steps"],
            preset["cfg"],
            preset["upscale"],
            preset["detail_steps"],
            hires_value,
            realism_value,
            selected_mode,
        )


    def toggle_face_detailer_controls(enabled):
        """Show/hide controls specific to Face Detailer."""
        enabled = bool(enabled)
        return (
            gr.Textbox(visible=enabled),
            gr.Slider(visible=enabled),
        )


    def toggle_hand_detailer_controls(enabled):
        """Show/hide controls specific to Hand Detailer."""
        enabled = bool(enabled)
        return (
            gr.Textbox(visible=enabled),
            gr.Slider(visible=enabled),
        )


    def apply_aspect_shortcut(
        selected_aspect,
        current_width,
        current_height,
    ):
        """
        Apply a quick aspect ratio while preserving approximately
        the current base pixel workload.

        Dimensions are rounded to multiples of 8 for SDXL.
        """
        if selected_aspect == "Custom":
            return current_width, current_height

        try:
            current_width = float(current_width)
            current_height = float(current_height)
        except (TypeError, ValueError):
            current_width = 768.0
            current_height = 1024.0

        current_width = max(
            256.0,
            min(1536.0, current_width),
        )
        current_height = max(
            256.0,
            min(1536.0, current_height),
        )

        ratios = {
            "Portrait 3:4": 3.0 / 4.0,
            "Square 1:1": 1.0,
            "Landscape 4:3": 4.0 / 3.0,
        }

        ratio = ratios.get(selected_aspect)

        if ratio is None:
            return current_width, current_height

        area = current_width * current_height

        new_width = (area * ratio) ** 0.5
        new_height = new_width / ratio

        # Keep both dimensions inside current UI limits.
        scale = min(
            1.0,
            1536.0 / new_width,
            1536.0 / new_height,
        )

        new_width *= scale
        new_height *= scale

        def round_to_8(value):
            value = round(value / 8.0) * 8
            return int(
                max(
                    256,
                    min(1536, value),
                )
            )

        return (
            round_to_8(new_width),
            round_to_8(new_height),
        )


    def swap_width_height(
        current_width,
        current_height,
        selected_aspect,
    ):
        """Swap width/height without changing pixel count."""
        swapped_aspect = {
            "Portrait 3:4": "Landscape 4:3",
            "Landscape 4:3": "Portrait 3:4",
            "Square 1:1": "Square 1:1",
        }.get(
            selected_aspect,
            "Custom",
        )

        return (
            current_height,
            current_width,
            swapped_aspect,
        )


    def reset_aspect_shortcut():
        """Manual/preset dimension changes return selector to Custom."""
        return "Custom"


    def selected_original_download(
        request: gr.Request,
        evt: gr.SelectData,
    ):
        import os as _dl_os
        import re as _dl_re

        if not evt.selected:
            return None

        index = evt.index

        if isinstance(index, tuple):
            index = index[0]

        try:
            index = int(index)
        except (TypeError, ValueError):
            return None

        session_hash = (
            getattr(request, "session_hash", None)
            if request is not None
            else None
        ) or "no-session"

        safe_session = _dl_re.sub(
            r"[^A-Za-z0-9_.-]+",
            "_",
            session_hash,
        )[:96]

        paths = _originals_by_session.get(
            safe_session,
            [],
        )

        if not 0 <= index < len(paths):
            return None

        path = paths[index]

        if not _dl_os.path.isfile(path):
            return None

        print(
            "JUGGERNAUT_DOWNLOAD_SELECTED "
            f"index={index} "
            f"file={_dl_os.path.basename(path)}",
            flush=True,
        )

        return path


    GALLERY_CSS = """
    #generated_gallery,
    #generated_gallery > div,
    #generated_gallery .grid-wrap,
    #generated_gallery .grid-container {
        height: auto !important;
        max-height: none !important;
    }

    #generated_gallery .grid-wrap,
    #generated_gallery .grid-container {
        overflow: visible !important;
    }

    @media (min-width: 900px) {
        #generated_gallery .grid-container {
            display: grid !important;
            grid-template-columns:
                repeat(4, minmax(0, 1fr)) !important;
            grid-auto-flow: row !important;
            grid-auto-rows: 360px !important;
            gap: 8px !important;
        }

        #generated_gallery .grid-container > * {
            min-width: 0 !important;
            width: 100% !important;
            height: 360px !important;
            max-height: 360px !important;
        }

        #generated_gallery .grid-container img {
            width: 100% !important;
            height: 100% !important;
            max-height: 360px !important;
            object-fit: contain !important;
        }
    }

    /* desktop only */
    @media (min-width: 900px) {
        #desktop_workspace {
            align-items: flex-start !important;
            gap: 12px !important;
        }

        #desktop_controls,
        #desktop_output {
            min-width: 0 !important;
            gap: 6px !important;
        }

        #desktop_controls .block,
        #desktop_output .block {
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }

        /* Prompt boxes auto-grow with content (Gradio autogrow),
           capped so very long prompts scroll instead of pushing
           the layout; mobile keeps Gradio defaults. */
        #prompt_box textarea {
            min-height: 96px !important;
            max-height: 22em !important;
            overflow-y: auto !important;
        }

        #negative_box textarea {
            min-height: 62px !important;
            max-height: 16em !important;
            overflow-y: auto !important;
        }

        #face_prompt_box textarea,
        #hand_prompt_box textarea {
            min-height: 56px !important;
            max-height: 10em !important;
            overflow-y: auto !important;
        }

        #generation_info_box textarea {
            min-height: 96px !important;
            max-height: 28em !important;
            overflow-y: auto !important;
        }
        #inpaint_prompt_box textarea,
        #inpaint_negative_box textarea {
            min-height: 62px !important;
            max-height: 16em !important;
            overflow-y: auto !important;
        }

        #generate_button {
            min-height: 46px !important;
            height: 46px !important;
            font-weight: 600 !important;
        }
    }

    /* preserve mobile as single column */
    @media (max-width: 899px) {
        #desktop_workspace {
            display: block !important;
        }

        #desktop_controls,
        #desktop_output {
            width: 100% !important;
            min-width: 100% !important;
            max-width: 100% !important;
        }
    }

    /* ---- (1) Gradio fullscreen preview: fill the viewport (desktop) ---- */
    @media (min-width: 900px) {
        #generated_gallery.fullscreen,
        #generated_gallery.fullscreen > div,
        #generated_gallery.fullscreen .gallery-container,
        #generated_gallery.fullscreen .preview {
            height: 100vh !important;
            max-height: 100vh !important;
        }
        #generated_gallery.fullscreen .preview .media-button,
        #generated_gallery.fullscreen .preview .media-button img {
            height: calc(100vh - 150px) !important;
            max-height: calc(100vh - 150px) !important;
            width: 100% !important;
            object-fit: contain !important;
        }
        #generated_gallery.fullscreen .preview {
            padding-top: 44px !important;
            box-sizing: border-box !important;
        }
        /* Exit-fullscreen / Close buttons: pinned to the viewport corner, above everything */
        #generated_gallery.fullscreen .icon-button-wrapper,
        #generated_gallery.fullscreen .icon-buttons {
            position: fixed !important;
            top: 10px !important;
            right: 28px !important;
            left: auto !important;
            z-index: 100001 !important;
            background: rgba(255, 255, 255, 0.92) !important;
            border: 1px solid rgba(0, 0, 0, 0.15) !important;
            border-radius: 10px !important;
            padding: 4px 6px !important;
            box-shadow: 0 2px 10px rgba(0, 0, 0, 0.18) !important;
            display: flex !important;
            gap: 6px !important;
        }
        #generated_gallery.fullscreen .icon-button-wrapper button,
        #generated_gallery.fullscreen .icon-buttons button {
            width: 34px !important;
            height: 34px !important;
        }
        #generated_gallery .thumbnail-item { cursor: pointer; }
        #generated_gallery .preview .media-button,
        #generated_gallery .preview .media-button img { cursor: default; }
    }
    /* NOTE: mobile rules for #jug-lightbox live in LIGHTBOX_HEAD (<style>), because
       Gradio scopes @media blocks under .gradio-container and the lightbox is
       appended to <body>, outside that container. */
    #jug-lightbox .jl-stage img { touch-action: none; }
    #original_file_link { display: none !important; }
    /* (#4) while a result is still streaming in, Gradio briefly renders a broken
       <img> with its alt text; keep that flash invisible. */
    #generated_gallery .thumbnail-item img,
    #generated_gallery .preview img { color: transparent !important; font-size: 0 !important; }
    /* ---- (2) custom lightbox ---- */
    #jug-lightbox {
        position: fixed; inset: 0; z-index: 100000;
        background: rgba(6, 6, 8, 0.97);
        display: none; flex-direction: column;
        color: #eee; font-family: system-ui, sans-serif;
        user-select: none;
    }
    #jug-lightbox.open { display: flex; }
    #jug-lightbox .jl-bar {
        display: flex; align-items: center; gap: 10px;
        padding: 10px 14px; height: 52px; flex: 0 0 52px;
        background: rgba(0,0,0,0.55);
    }
    #jug-lightbox .jl-bar .jl-title { flex: 1; font-size: 13px; opacity: .85; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    #jug-lightbox .jl-bar button {
        background: rgba(255,255,255,0.10); color: #fff; border: 1px solid rgba(255,255,255,0.18);
        border-radius: 8px; padding: 7px 12px; font-size: 13px; cursor: pointer;
    }
    #jug-lightbox .jl-bar button:hover { background: rgba(255,255,255,0.22); }
    #jug-lightbox .jl-bar button.jl-primary { background: #f97316; border-color: #f97316; font-weight: 600; }
    #jug-lightbox .jl-stage { position: relative; flex: 1; overflow: hidden; display: flex; align-items: center; justify-content: center; cursor: grab; }
    #jug-lightbox .jl-stage.dragging { cursor: grabbing; }
    #jug-lightbox .jl-stage img {
        max-width: 100%; max-height: 100%; object-fit: contain;
        transform-origin: center center; will-change: transform;
        transition: transform 60ms linear;
        -webkit-user-drag: none;
    }
    #jug-lightbox .jl-nav {
        position: absolute; top: 50%; transform: translateY(-50%);
        background: rgba(0,0,0,0.45); color: #fff; border: 0; border-radius: 50%;
        width: 46px; height: 46px; font-size: 26px; cursor: pointer; opacity: .8;
    }
    #jug-lightbox .jl-nav:hover { opacity: 1; background: rgba(0,0,0,0.7); }
    #jug-lightbox .jl-prev { left: 16px; } #jug-lightbox .jl-next { right: 16px; }
    #jug-lightbox .jl-foot { flex: 0 0 30px; font-size: 12px; opacity: .7; text-align: center; padding: 6px; }
    #jug-lightbox .jl-hint-touch { display: none; }
    """

    LIGHTBOX_HEAD = r"""
<style>
  /* Lightbox mobile tweaks (unscoped: the lightbox is attached to <body>) */
  @media (max-width: 899px) {
    #jug-lightbox .jl-bar .jl-title { display: none; }
    #jug-lightbox .jl-bar button { padding: 8px 10px; font-size: 12px; }
    #jug-lightbox .jl-nav { width: 40px; height: 40px; opacity: .6; }
    #jug-lightbox .jl-foot { font-size: 11px; }
    #jug-lightbox .jl-hint-desk { display: none; }
    #jug-lightbox .jl-hint-touch { display: inline; }
  }
</style>
<script>
(function () {
  if (window.__jugLightbox) return;
  var desktop = function () { return window.matchMedia('(min-width: 900px)').matches; };
  var box = null, img = null, title = null, foot = null, zoomBtn = null;
  var idx = 0, scale = 1, tx = 0, ty = 0, drag = null, origToken = 0, justDragged = false;

  function q(sel, root) { return (root || document).querySelector(sel); }
  function qa(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function thumbs() {
    var g = q('#generated_gallery'); if (!g) return [];
    // In Gradio preview mode the strip thumbnails are the live ones; grid copies may still exist.
    var scope = g.querySelector('.preview .thumbnails') || g;
    var t = qa('.thumbnail-item', scope).filter(function (el) { return el.querySelector('img'); });
    var seen = {}; return t.filter(function (el) { var k = el.querySelector('img').src; if (seen[k]) return false; seen[k] = 1; return true; });
  }
  function currentIndex() {
    var t = thumbs(); var i = t.findIndex(function (el) { return el.classList.contains('selected'); });
    return i < 0 ? 0 : i;
  }
  function downloadAnchor() {
    var root = q('#original_file_link'); if (!root) return null;
    var a = qa('a[href]', root).filter(function (x) { return /file=|\/file\//.test(x.href); })[0] || q('a[href]', root);
    return a || null;
  }
  function build() {
    if (box) return;
    box = document.createElement('div'); box.id = 'jug-lightbox';
    box.innerHTML =
      '<div class="jl-bar">' +
        '<span class="jl-title"></span>' +
        '<button class="jl-zoom" title="Zoom (wheel / click image)">Fit</button>' +
        '<button class="jl-primary jl-download" title="Download original PNG">&#x2B73; Download Original PNG</button>' +
        '<button class="jl-close" title="Close (Esc)">&#x2715; Close</button>' +
      '</div>' +
      '<div class="jl-stage"><button class="jl-nav jl-prev">&#8249;</button><img alt=""><button class="jl-nav jl-next">&#8250;</button></div>' +
      '<div class="jl-foot">' +
        '<span class="jl-hint-desk">Wheel / click = zoom &nbsp;•&nbsp; drag = pan &nbsp;•&nbsp; &larr; &rarr; = prev/next &nbsp;•&nbsp; Esc = close</span>' +
        '<span class="jl-hint-touch">Pinch / double-tap = zoom &nbsp;•&nbsp; drag = pan &nbsp;•&nbsp; swipe = prev/next</span>' +
      '</div>';
    document.body.appendChild(box);
    img = q('img', box); title = q('.jl-title', box); foot = q('.jl-foot', box); zoomBtn = q('.jl-zoom', box);
    var stage = q('.jl-stage', box);
    q('.jl-close', box).onclick = close;
    q('.jl-prev', box).onclick = function (e) { e.stopPropagation(); step(-1); };
    q('.jl-next', box).onclick = function (e) { e.stopPropagation(); step(1); };
    q('.jl-download', box).onclick = function (e) { e.stopPropagation(); downloadOriginal(); };
    zoomBtn.onclick = function () { setScale(scale > 1.01 ? 1 : 2); };
    img.addEventListener('click', function (e) { if (justDragged) return; setScale(scale < 1.5 ? 2 : (scale < 3.5 ? 4 : 1), e); });
    stage.addEventListener('wheel', function (e) { e.preventDefault(); setScale(Math.min(8, Math.max(1, scale * (e.deltaY < 0 ? 1.15 : 1 / 1.15))), e); }, { passive: false });
    stage.addEventListener('mousedown', function (e) { if (e.target !== img) return; drag = { x: e.clientX, y: e.clientY, tx: tx, ty: ty, moved: false }; stage.classList.add('dragging'); e.preventDefault(); });
    window.addEventListener('mousemove', function (e) { if (!drag) return; var dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true; tx = drag.tx + dx; ty = drag.ty + dy; apply(); });
    window.addEventListener('mouseup', function () { if (drag) { justDragged = drag.moved; drag = null; stage.classList.remove('dragging'); setTimeout(function () { justDragged = false; }, 50); } });
    stage.addEventListener('click', function (e) { if (e.target === stage) close(); });
    // ---- touch: 1 finger drag = pan (or swipe prev/next when not zoomed), 2 fingers = pinch zoom, double-tap = zoom
    var touch = null, lastTap = 0;
    function dist(t) { var dx = t[0].clientX - t[1].clientX, dy = t[0].clientY - t[1].clientY; return Math.sqrt(dx * dx + dy * dy); }
    stage.addEventListener('touchstart', function (e) {
      if (e.touches.length === 1) {
        var t = e.touches[0]; var now = Date.now();
        if (now - lastTap < 300) { setScale(scale > 1.01 ? 1 : 2.5, { clientX: t.clientX, clientY: t.clientY }); lastTap = 0; touch = null; e.preventDefault(); return; }
        lastTap = now;
        touch = { mode: 'pan', x: t.clientX, y: t.clientY, tx: tx, ty: ty, moved: false };
      } else if (e.touches.length === 2) {
        touch = { mode: 'pinch', d0: dist(e.touches), s0: scale, cx: (e.touches[0].clientX + e.touches[1].clientX) / 2, cy: (e.touches[0].clientY + e.touches[1].clientY) / 2 };
      }
    }, { passive: false });
    stage.addEventListener('touchmove', function (e) {
      if (!touch) return;
      e.preventDefault();
      if (touch.mode === 'pan' && e.touches.length === 1) {
        var t = e.touches[0]; var dx = t.clientX - touch.x, dy = t.clientY - touch.y;
        if (Math.abs(dx) + Math.abs(dy) > 6) touch.moved = true;
        if (scale > 1.01) { tx = touch.tx + dx; ty = touch.ty + dy; apply(); } else { touch.dx = dx; }
      } else if (touch.mode === 'pinch' && e.touches.length === 2) {
        var s = Math.min(8, Math.max(1, touch.s0 * dist(e.touches) / touch.d0));
        setScale(s, { clientX: touch.cx, clientY: touch.cy });
      }
    }, { passive: false });
    stage.addEventListener('touchend', function (e) {
      if (touch && touch.mode === 'pan' && scale <= 1.01 && touch.moved && Math.abs(touch.dx || 0) > 60) { step(touch.dx < 0 ? 1 : -1); }
      if (e.touches.length === 0) touch = null;
    });
    document.addEventListener('keydown', function (e) {
      if (!box.classList.contains('open')) return;
      if (e.key === 'Escape') close();
      else if (e.key === 'ArrowLeft') step(-1);
      else if (e.key === 'ArrowRight') step(1);
      else if (e.key === '+' || e.key === '=') setScale(Math.min(8, scale * 1.25));
      else if (e.key === '-') setScale(Math.max(1, scale / 1.25));
      else if (e.key === '0') setScale(1);
    });
  }
  function apply() {
    if (scale <= 1.001) { tx = 0; ty = 0; }
    img.style.transform = 'translate(' + tx + 'px,' + ty + 'px) scale(' + scale + ')';
    zoomBtn.textContent = scale <= 1.001 ? 'Fit' : Math.round(scale * 100) + '%';
  }
  function setScale(s, e) {
    if (e && img && s > scale) {
      var r = img.getBoundingClientRect();
      var cx = e.clientX - (r.left + r.width / 2), cy = e.clientY - (r.top + r.height / 2);
      var k = s / scale; tx = tx - cx * (k - 1); ty = ty - cy * (k - 1);
    }
    scale = s; apply();
  }
  function selectThumb(i) {
    var t = thumbs(); if (!t[i]) return false;
    if (!t[i].classList.contains('selected')) { t[i].click(); }
    return true;
  }
  function show(i) {
    var t = thumbs(); if (!t.length) return;
    idx = (i + t.length) % t.length;
    var th = t[idx].querySelector('img');
    var capEl = t[idx].querySelector('.caption-label, .caption');
    var cap = (capEl && capEl.textContent.trim()) || '';
    scale = 1; tx = 0; ty = 0;
    img.src = th.src; apply();
    title.textContent = (idx + 1) + ' / ' + t.length + (cap ? ' — ' + cap : '');
    foot.textContent = 'Loading original PNG…';
    selectThumb(idx);
    var token = ++origToken;
    var before = (downloadAnchor() || {}).href || '';
    var tries = 0;
    (function poll() {
      if (token !== origToken) return;
      var a = downloadAnchor();
      var ok = a && a.href && (a.href !== before || tries > 6);
      if (ok) {
        var probe = new Image();
        probe.onload = function () {
          if (token !== origToken) return;
          img.src = a.href;
          foot.textContent = 'Original ' + probe.naturalWidth + '×' + probe.naturalHeight + ' px  •  wheel/click = zoom • drag = pan • ← → = prev/next • Esc = close';
        };
        probe.onerror = function () { foot.textContent = 'Showing preview (original will download via the button)'; };
        probe.src = a.href;
      } else if (tries++ < 20) { setTimeout(poll, 250); }
      else { foot.textContent = 'Showing preview — use the Download button for the original PNG'; }
    })();
  }
  function step(d) { show(idx + d); }
  var autoPreview = false;
  function open(i, fromGrid) {
    build();
    if (!thumbs().length) return;
    autoPreview = !!fromGrid;
    if (typeof i !== 'number') i = currentIndex();
    box.classList.add('open'); document.body.style.overflow = 'hidden';
    show(i);
  }
  function close() {
    if (!box) return; box.classList.remove('open'); document.body.style.overflow = '';
    if (autoPreview) {
      autoPreview = false;
      var g = q('#generated_gallery'); var x = g && g.querySelector('.preview button[aria-label="Close"]');
      if (x) x.click();
    }
  }
  function downloadOriginal() {
    selectThumb(idx);
    var tries = 0;
    (function poll() {
      var a = downloadAnchor();
      if (a && a.href) { var tmp = document.createElement('a'); tmp.href = a.href; tmp.download = a.getAttribute('download') || 'original.png'; document.body.appendChild(tmp); tmp.click(); tmp.remove(); return; }
      var root = q('#download_original_btn'); var b = root && (root.tagName === 'BUTTON' ? root : root.querySelector('button'));
      if (tries++ < 12) setTimeout(poll, 250); else if (b) b.click();
    })();
  }
  document.addEventListener('dblclick', function (e) {
    var g = e.target.closest && e.target.closest('#generated_gallery'); if (!g) return;
    var th = e.target.closest('.thumbnail-item');
    var i = th ? thumbs().indexOf(th) : currentIndex();
    e.preventDefault(); e.stopPropagation();
    open(i < 0 ? 0 : i);
  }, true);
  window.__jugSuppressOnce = false;
  document.addEventListener('click', function (e) {
    var g = e.target.closest && e.target.closest('#generated_gallery'); if (!g) return;
    if (g.querySelector('.preview')) return;                 // classic preview open: leave Gradio alone
    var th = e.target.closest('.thumbnail-item'); if (!th) return;
    if (window.__jugSuppressOnce) { window.__jugSuppressOnce = false; return; }
    var i = thumbs().indexOf(th);
    setTimeout(function () { open(i < 0 ? 0 : i, true); }, 120);   // let Gradio select + open its preview first
  }, true);
  function openClassic() {
    var g = q('#generated_gallery'); if (!g) return;
    if (g.querySelector('.preview')) return;                 // already open
    var t = thumbs(); if (!t.length) return;
    var i = currentIndex();
    window.__jugSuppressOnce = true;
    t[i].click();
  }
  // Hide the txt2img Generate button while the Inpaint tab is active
  // (client-side only: instant, no server round trip, no race on fast clicks).
  function syncGenerateButton() {
    var btn = q('#generate_button'); var tabs = qa('#main_tabs [role="tab"]');
    if (!btn || !tabs.length) return;
    var sel = tabs.filter(function (t) { return t.getAttribute('aria-selected') === 'true'; })[0];
    var onInpaint = !!sel && /Inpaint/i.test(sel.textContent || '');
    btn.style.display = onInpaint ? 'none' : '';
  }
  document.addEventListener('click', function (e) {
    if (e.target && e.target.closest && e.target.closest('#main_tabs [role="tab"]')) setTimeout(syncGenerateButton, 0);
  }, true);
  new MutationObserver(function () { syncGenerateButton(); })
    .observe(document.documentElement, { attributes: true, subtree: true, attributeFilter: ['aria-selected'] });
  syncGenerateButton();
  window.__jugLightbox = { open: open, close: close, openClassic: openClassic, syncGenerateButton: syncGenerateButton };
})();
</script>
"""

    # ---- Aperture Studio: force dark mode + brand/compact styling ----
    STUDIO_HEAD = r"""
<script>
(function () {
  function forceDark() {
    try {
      document.documentElement.classList.add('dark');
      if (document.body) document.body.classList.add('dark');
      var c = document.querySelector('.gradio-container');
      if (c) c.classList.add('dark');
    } catch (e) {}
  }
  forceDark();
  document.addEventListener('DOMContentLoaded', forceDark);

  // ---- session heartbeat: sign this device out when the password changes ----
  var signedOut = false;
  function showSignedOut(reason) {
    if (signedOut) return; signedOut = true;
    var msg = reason === 'expired'
      ? 'Signed out after 30 minutes of inactivity. Reloading &mdash; please sign in again.'
      : reason === 'no-session'
        ? 'Your session needs to be refreshed. Reloading &mdash; please sign in again.'
        : 'The password was changed. Reloading &mdash; sign in with the new password.';
    var o = document.createElement('div');
    o.id = 'jug-signed-out';
    o.style.cssText = 'position:fixed;inset:0;z-index:100010;background:rgba(6,6,8,.96);color:#e7eaf0;display:flex;align-items:center;justify-content:center;text-align:center;font-family:Inter,system-ui,sans-serif;padding:24px';
    o.innerHTML = '<div><div style="font-size:34px;margin-bottom:10px">&#128274;</div>' +
      '<div style="font-size:18px;font-weight:700;margin-bottom:6px">Signed out</div>' +
      '<div style="color:#8b93a7;font-size:14px">' + msg + '</div></div>';
    document.body.appendChild(o);
    setTimeout(function () { location.reload(); }, 2500);
  }
  function pingAuth() {
    if (signedOut) return;
    // A hidden tab must not keep the web container awake: every request resets
    // the idle timer, so a forgotten background tab would bill CPU + RAM all
    // day. Nothing is lost - visibilitychange and focus both ping immediately
    // when the tab comes back, so a sign-out is noticed the moment it matters.
    if (document.hidden) return;
    try {
      fetch(new URL('/auth/ping', location.origin).toString(), { cache: 'no-store', credentials: 'same-origin' })
        .then(function (r) { if (r.status === 401) showSignedOut(r.headers.get('X-Auth-Reason') || 'invalid'); })
        .catch(function () {});
    } catch (e) {}
  }
  setInterval(pingAuth, 20000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) pingAuth(); });
  window.addEventListener('focus', pingAuth);
  new MutationObserver(function () {
    var c = document.querySelector('.gradio-container');
    if (c && !c.classList.contains('dark')) c.classList.add('dark');
    if (document.body && !document.body.classList.contains('dark')) document.body.classList.add('dark');
  }).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['class'] });
})();
</script>
"""

    STUDIO_CSS = """
    /* ---------- Aperture Studio theme ---------- */
    body, .gradio-container { background: #0b0d12 !important; }
    .gradio-container { width: 100% !important; max-width: 1280px !important; margin: 0 auto !important; box-sizing: border-box !important; }
    footer, .built-with, a[href*="gradio.app"] { display: none !important; }

    /* header */
    #studio_header { align-items: center !important; gap: 12px !important; margin-bottom: 6px !important; }
    #studio_brand { flex: 1 1 100% !important; min-width: 0 !important; }
    #studio_brand .block, #studio_brand .prose { background: transparent !important; border: 0 !important; padding: 0 !important; box-shadow: none !important; }
    .st-brand { display: flex; align-items: center; gap: 12px; }
    .st-logo { width: 36px; height: 36px; border-radius: 10px; flex: 0 0 36px;
               background: radial-gradient(circle at 30% 30%, #ffbf47, #b86e00 70%);
               display: grid; place-items: center; color: #1a1200; font-size: 20px; font-weight: 700; }
    .st-name { font-size: 20px; font-weight: 700; color: #e7eaf0; letter-spacing: .2px; line-height: 1.2; white-space: nowrap; }
    #acc_account { margin-top: 12px !important; }
    .st-sub { font-size: 12.5px; color: #8b93a7; margin-top: 2px; }
    #header_controls { margin-bottom: 6px !important; min-width: 0 !important; }
    #header_controls > .form { display: flex !important; flex-direction: row !important; flex: 1 1 100% !important;
                               width: 100% !important; max-width: 720px !important; min-width: 0 !important;
                               gap: 8px !important; background: transparent !important; border: 0 !important; box-shadow: none !important; }
    #hdr_model, #hdr_gpu { flex: 1 1 0 !important; width: auto !important; min-width: 0 !important; }
    #hdr_model .block, #hdr_gpu .block { padding: 0 !important; background: transparent !important; border: 0 !important; }
    #hdr_model .wrap-inner, #hdr_gpu .wrap-inner { border-radius: 999px !important; width: 100% !important; }
    #hdr_model label > span, #hdr_gpu label > span { font-size: 11px !important; text-transform: uppercase; letter-spacing: .3px; }

    /* compact blocks */
    #desktop_controls .block, #desktop_output .block { border-radius: 12px !important; }
    #desktop_controls .form { border-radius: 12px !important; }
    #main_tabs .tab-nav button { font-weight: 600 !important; }
    #main_tabs .tabitem { padding: 10px 6px 0 6px !important; }
    #mode_radio .wrap { gap: 6px !important; }
    #mode_radio label { border-radius: 8px !important; font-weight: 600 !important; }
    #mode_radio .wrap > label > span { font-size: 13px !important; }
    #prompt_chips { gap: 8px !important; flex-wrap: wrap !important; margin-top: -4px !important; }
    #prompt_chips .form { border: 0 !important; background: transparent !important; }
    #prompt_chips label { border-radius: 999px !important; padding: 5px 12px !important; font-size: 12.5px !important; }
    #generate_button { margin-top: 6px !important; font-size: 15px !important; letter-spacing: .2px; box-shadow: 0 8px 24px rgba(245,165,36,.22) !important; }
    #acc_settings, #acc_advanced, #acc_detailer { margin-top: 8px !important; }
    #acc_settings > .label-wrap, #acc_advanced > .label-wrap, #acc_detailer > .label-wrap { font-weight: 600 !important; font-size: 13.5px !important; }
    #inpaint_help { font-size: 12.5px !important; color: #8b93a7 !important; }

    /* results */
    #generated_gallery { border-radius: 14px !important; }
    #gallery_actions { gap: 8px !important; margin-top: 4px !important; }
    #gallery_actions button { flex: 1 1 0 !important; }
    #generation_info_box textarea { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace !important; font-size: 12px !important; line-height: 1.45 !important; }

    @media (min-width: 900px) {
        #generated_gallery { min-height: 540px !important; }
        #generated_gallery .grid-wrap { min-height: 500px !important; }
    }
    @media (max-width: 899px) {
        .st-sub { display: none; }
        #header_controls > .form { max-width: none !important; }
        #hdr_model, #hdr_gpu { flex: 1 1 0 !important; width: auto !important; min-width: 0 !important; }
        #hdr_model input, #hdr_gpu input { width: 100% !important; min-width: 0 !important; padding-right: 34px !important; text-overflow: ellipsis !important; }
        #hdr_model .icon-wrap, #hdr_gpu .icon-wrap { right: 10px !important; }
        /* chips side by side; every level gets min-width:0 so the row can never
           widen the page (Gradio's .form wrapper otherwise wraps the blocks) */
        #prompt_chips { flex-wrap: nowrap !important; min-width: 0 !important; }
        #prompt_chips > .form { flex: 1 1 100% !important; flex-direction: row !important; flex-wrap: nowrap !important; gap: 6px !important; min-width: 0 !important; }
        #prompt_chips > .form > .block { flex: 1 1 0 !important; min-width: 0 !important; width: auto !important; overflow: hidden !important; }
        #prompt_chips label { width: 100% !important; min-width: 0 !important; justify-content: flex-start !important; font-size: 12px !important; line-height: 1.2 !important; padding: 5px 8px !important; white-space: normal !important; }
        #prompt_chips label span { min-width: 0 !important; overflow-wrap: anywhere !important; }
    }
    @media (max-width: 1180px) {
        .st-sub { display: none; }
        #header_controls > .form { max-width: none !important; }
    }
    """

    # ========================================================
    # HTTP BASIC AUTH  (password hash lives on the config Volume)
    # ========================================================

    import hashlib as _hl
    import json as _json
    import os as _os
    import time as _time

    def _pbkdf2_encode(password, salt=None, iterations=200000):
        salt = salt or base64.b64encode(_os.urandom(16)).decode()
        digest = _hl.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations
        )
        return f"pbkdf2_sha256${iterations}${salt}${base64.b64encode(digest).decode()}"

    def _pbkdf2_verify(password, encoded):
        try:
            algo, iterations, salt, _digest = encoded.split("$", 3)
            if algo != "pbkdf2_sha256":
                return False
            candidate = _pbkdf2_encode(password, salt=salt, iterations=int(iterations))
            return secrets.compare_digest(candidate, encoded)
        except Exception:
            return False

    _auth_state = {"checked": 0.0, "mtime": None, "user": UI_USER, "hash": None}

    def _load_auth_config(force=False):
        """Re-read /config/auth.json at most every 5 s (tiny file)."""
        now = _time.monotonic()
        if not force and now - _auth_state["checked"] < 5.0:
            return
        _auth_state["checked"] = now
        if force or _auth_state["mtime"] is None:
            # Fresh container / just changed: make sure we see the latest committed
            # Volume state before reading (Volumes are eventually consistent).
            try:
                config_volume.reload()
            except Exception as error:  # noqa: BLE001
                print(f"APERTURE_AUTH volume reload skipped: {error!r}", flush=True)
        try:
            mtime = _os.path.getmtime(AUTH_CONFIG_PATH)
        except OSError:
            _auth_state.update(mtime=None, user=UI_USER, hash=None)
            return
        if mtime == _auth_state["mtime"] and not force:
            return
        try:
            with open(AUTH_CONFIG_PATH, "r", encoding="utf-8") as fh:
                data = _json.load(fh)
            _auth_state.update(
                mtime=mtime,
                user=str(data.get("username") or UI_USER),
                hash=str(data.get("password_hash") or "") or None,
            )
            print("APERTURE_AUTH config loaded", flush=True)
        except Exception as error:  # noqa: BLE001
            print(f"APERTURE_AUTH config unreadable, using fallback: {error!r}", flush=True)
            _auth_state.update(mtime=None, user=UI_USER, hash=None)

    def _check_login(username, password):
        _load_auth_config()
        if not secrets.compare_digest(username, _auth_state["user"]):
            return False
        if _auth_state["hash"]:
            return _pbkdf2_verify(password, _auth_state["hash"])
        return secrets.compare_digest(password, UI_PASSWORD)

    _pw_guard = {"failures": 0, "locked_until": 0.0}

    # ---- idle session (HTTP Basic auth is stateless, so we add a signed cookie) ----
    SESSION_IDLE_SECONDS = 30 * 60
    SESSION_COOKIE = "aps"
    SESSION_KEY_PATH = "/config/session.key"
    _session_state = {"key": None}

    def _session_key():
        if _session_state["key"]:
            return _session_state["key"]
        try:
            with open(SESSION_KEY_PATH, "rb") as fh:
                key = fh.read().strip()
            if len(key) < 32:
                raise ValueError("short key")
        except Exception:
            key = base64.b64encode(_os.urandom(32))
            try:
                _os.makedirs(_os.path.dirname(SESSION_KEY_PATH), exist_ok=True)
                with open(SESSION_KEY_PATH, "wb") as fh:
                    fh.write(key)
                config_volume.commit()
            except Exception as error:  # noqa: BLE001
                print(f"APERTURE_AUTH session key not persisted: {error!r}", flush=True)
        _session_state["key"] = key
        return key

    def _session_token(ts):
        import hmac as _hmac
        sig = _hmac.new(_session_key(), str(ts).encode(), _hl.sha256).hexdigest()[:32]
        return f"{ts}.{sig}"

    def _session_token_ts(token):
        """Return the timestamp inside a valid token, else None."""
        import hmac as _hmac
        try:
            ts_str, sig = token.split(".", 1)
            ts = int(ts_str)
            good = _hmac.new(_session_key(), str(ts).encode(), _hl.sha256).hexdigest()[:32]
            return ts if _hmac.compare_digest(good, sig) else None
        except Exception:
            return None

    _NO_ACTIVITY_PREFIXES = ("/auth/ping", "/assets/", "/theme.css", "/favicon", "/gradio_api/heartbeat/", "/gradio_api/queue/data")

    def _counts_as_activity(path):
        return not path.startswith(_NO_ACTIVITY_PREFIXES)

    def prewarm_gpu(gpu_choice_value, enabled):
        """Page-open hook: start the selected GPU pool in the background so
        the first image does not pay the full cold start."""
        enabled = bool(enabled)
        if enabled:
            try:
                selected = GPU_OPTIONS.get(gpu_choice_value, "L4")
                Model.with_options(
                    gpu=selected,
                    max_containers=1,
                    scaledown_window=GPU_SCALEDOWN_SECONDS,
                )().ready.spawn()
                print(f"APERTURE_PREWARM gpu={selected}", flush=True)
            except Exception as error:  # noqa: BLE001
                print(f"APERTURE_PREWARM failed: {error!r}", flush=True)
        return gr.update(value=enabled)

    def change_password(current_pw, admin_secret, new_pw, confirm_pw):
        """UI handler: needs the current password AND the admin secret."""
        clear = ("", "", "", "")
        now = _time.monotonic()
        if now < _pw_guard["locked_until"]:
            wait = int(_pw_guard["locked_until"] - now) + 1
            return (f"⛔ Too many failed attempts. Try again in {wait} s.",) + clear

        current_pw = (current_pw or "").strip()
        admin_secret = (admin_secret or "").strip()
        new_pw = (new_pw or "").strip()
        confirm_pw = (confirm_pw or "").strip()

        ok = _check_login(_auth_state["user"], current_pw) and _pbkdf2_verify(
            admin_secret, ADMIN_SECRET_HASH
        )
        if not ok:
            _pw_guard["failures"] += 1
            if _pw_guard["failures"] >= 5:
                _pw_guard["failures"] = 0
                _pw_guard["locked_until"] = now + 60
            print("APERTURE_AUTH password change refused (bad current password / secret)", flush=True)
            return ("❌ Current password or admin secret is wrong. Nothing changed.",) + clear

        if len(new_pw) < 6:
            return ("❌ New password must be at least 6 characters.",) + clear
        if new_pw != confirm_pw:
            return ("❌ New password and confirmation do not match.",) + clear
        if new_pw == current_pw:
            return ("ℹ️ New password is the same as the current one. Nothing changed.",) + clear
        if ":" in new_pw:
            return ("❌ The password cannot contain ':' (HTTP Basic auth limitation).",) + clear

        try:
            _os.makedirs(_os.path.dirname(AUTH_CONFIG_PATH), exist_ok=True)
            payload = {
                "username": _auth_state["user"],
                "password_hash": _pbkdf2_encode(new_pw),
                "updated_utc": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()),
            }
            # Atomic replace, keeping the previous bytes in hand. A truncated
            # auth.json (crash or container stop mid-write) makes
            # _load_auth_config fall back to the built-in password, which would
            # silently weaken the portal, so the file must never be written in
            # place. Same tmp + os.replace pattern as write_model_registry_file.
            previous = None
            if _os.path.isfile(AUTH_CONFIG_PATH):
                with open(AUTH_CONFIG_PATH, "rb") as fh:
                    previous = fh.read()
            tmp_path = AUTH_CONFIG_PATH + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as fh:
                _json.dump(payload, fh)
            _os.replace(tmp_path, AUTH_CONFIG_PATH)
            try:
                config_volume.commit()
            except Exception:
                # The durable copy still holds the OLD password. Undo locally,
                # otherwise this container alone would accept the new password
                # until it scales down, and the admin would be told the change
                # failed while it appeared to work.
                try:
                    if previous is None:
                        _os.remove(AUTH_CONFIG_PATH)
                    else:
                        with open(tmp_path, "wb") as fh:
                            fh.write(previous)
                        _os.replace(tmp_path, AUTH_CONFIG_PATH)
                except Exception as undo_error:  # noqa: BLE001
                    print(
                        f"APERTURE_AUTH password undo failed: {undo_error!r}",
                        flush=True,
                    )
                _load_auth_config(force=True)
                raise
            _load_auth_config(force=True)
            _pw_guard["failures"] = 0
            print("APERTURE_AUTH password changed", flush=True)
        except Exception as error:  # noqa: BLE001
            print(f"APERTURE_AUTH password change FAILED: {error!r}", flush=True)
            return (f"❌ Could not save the new password: {error}",) + clear

        return (
            "✅ Password changed. All signed-in devices — including this one — will be "
            "signed out within ~20 s and asked for the new password.",
        ) + clear

    # ---- Model Manager (admin secret required for every action) ----

    def _admin_ok(admin_secret):
        """Verify the admin secret with the same lockout counter as password changes.
        Returns an error string, or None when the secret is valid."""
        now = _time.monotonic()
        if now < _pw_guard["locked_until"]:
            wait = int(_pw_guard["locked_until"] - now) + 1
            return f"⛔ Too many failed attempts. Try again in {wait} s."
        if not _pbkdf2_verify((admin_secret or "").strip(), ADMIN_SECRET_HASH):
            _pw_guard["failures"] += 1
            if _pw_guard["failures"] >= 5:
                _pw_guard["failures"] = 0
                _pw_guard["locked_until"] = now + 60
            print("APERTURE_MODELS admin action refused (bad admin secret)", flush=True)
            return "❌ Admin secret is wrong. Nothing changed."
        _pw_guard["failures"] = 0
        return None

    def models_table_markdown():
        """Built-ins plus every registry entry (all statuses) as a Markdown table."""
        try:
            config_volume.reload()
        except Exception as error:  # noqa: BLE001
            print(f"APERTURE_MODELS volume reload skipped: {error!r}", flush=True)
        rows = ["| Model | Status | Size | Added |", "|---|---|---|---|"]
        for built_in in MODEL_REGISTRY:
            rows.append(f"| {built_in} | built-in | — | — |")
        for entry in read_model_registry_file()["models"]:
            if not isinstance(entry, dict):
                continue
            size = entry.get("size")
            if isinstance(size, (int, float)):
                size_txt = f"{size / 1e9:.2f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB"
            else:
                size_txt = "—"
            status_txt = entry.get("status", "?")
            if entry.get("kind") == "lora":
                status_txt = f"LoRA · {status_txt}"
            rows.append(
                f"| {entry.get('name', '?')} | {status_txt} | {size_txt} | "
                f"{str(entry.get('added_utc', '—'))[:10]} |"
            )
        return "\n".join(rows)

    def refresh_models_table():
        """Refresh button: table AND the admin dropdown (Blocks are built once per
        container, so the dropdown's choices are otherwise frozen at build time)."""
        names = registry_model_names()
        return models_table_markdown(), gr.update(choices=names, value=(names[0] if names else None))

    def refresh_mm_select():
        """Page-open hook: repopulate the admin dropdown from the registry."""
        names = registry_model_names()
        return gr.update(choices=names, value=(names[0] if names else None))

    def stage_model(url, name, kind, admin_secret):
        """Streams status while the CPU downloader function runs; the admin
        secret field is always cleared. Outputs: status, table, admin dropdown, secret."""
        error = _admin_ok(admin_secret)
        if error:
            yield error, gr.update(), gr.update(), ""
            return
        url = (url or "").strip()
        name = " ".join((name or "").split())
        kind = "lora" if str(kind or "").strip().lower() == "lora" else "checkpoint"
        if not url or not name:
            yield "❌ Both the file URL and a display name are required.", gr.update(), gr.update(), ""
            return
        started = _time.monotonic()
        yield f"⏳ Starting download of **{name}** ({kind}) …", gr.update(), gr.update(), ""
        try:
            call = download_checkpoint.spawn(url, name, kind)
            while True:
                try:
                    result = call.get(timeout=10)
                    break
                except TimeoutError:
                    # Poll timeout only (FunctionCall.get raises the builtin
                    # TimeoutError). Modal's own exceptions — including
                    # FunctionTimeoutError when the remote job exceeds its 3600 s
                    # limit — are NOT subclasses of it and propagate to the
                    # handler below as terminal failures.
                    elapsed = int(_time.monotonic() - started)
                    if elapsed > 3900:  # remote limit is 3600 s; never poll forever
                        raise RuntimeError("download job did not finish within 65 minutes")
                    yield (
                        f"⏳ Downloading and verifying **{name}** … {elapsed} s elapsed "
                        "(a 6.5 GB checkpoint typically takes 2–6 minutes)"
                    ), gr.update(), gr.update(), ""
        except Exception as error:  # noqa: BLE001
            print(f"APERTURE_MODELS stage_model FAILED: {error!r}", flush=True)
            yield f"❌ Download job failed: {error}", models_table_markdown(), refresh_mm_select(), ""
            return
        if result.get("ok") and kind == "lora":
            yield f"✅ {result['message']} Select it under Settings → LoRA (reload the page to see it).", models_table_markdown(), refresh_mm_select(), ""
        elif result.get("ok"):
            yield f"✅ {result['message']} It is *staged*; activation comes in the next step.", models_table_markdown(), refresh_mm_select(), ""
        else:
            yield f"❌ {result.get('message', 'unknown error')}", models_table_markdown(), refresh_mm_select(), ""

    def save_civitai_key(api_key, admin_secret):
        """Outputs: status, cleared key field, cleared admin-secret field."""
        error = _admin_ok(admin_secret)
        if error:
            return error, "", ""
        api_key = (api_key or "").strip()
        try:
            if api_key:
                _os.makedirs(_os.path.dirname(CIVITAI_KEY_PATH), exist_ok=True)
                with open(CIVITAI_KEY_PATH, "w", encoding="utf-8") as fh:
                    fh.write(api_key)
                message = "✅ Civitai API key saved."
            else:
                try:
                    _os.remove(CIVITAI_KEY_PATH)
                except FileNotFoundError:
                    pass
                message = "✅ Civitai API key removed."
            config_volume.commit()
        except Exception as error:  # noqa: BLE001
            print(f"APERTURE_MODELS civitai key save FAILED: {error!r}", flush=True)
            return f"❌ Could not save the key: {error}", "", ""
        return message, "", ""

    # ---- Model Manager step 2: test-load / activate / hide / default / delete / rollback ----

    def registry_model_names(reload=True):
        """Names of all registry (non-built-in) entries, any status, for the admin dropdown."""
        if reload:
            try:
                config_volume.reload()
            except Exception:  # noqa: BLE001
                pass
        return [
            m.get("name") for m in read_model_registry_file()["models"]
            if isinstance(m, dict) and isinstance(m.get("name"), str)
        ]

    def _mm_outputs(status_text, reload=True):
        """Common outputs: status, table, dropdown choices, cleared admin secret.
        `reload=False` after a RegistryStateUncertain: a Volume reload may
        implicitly commit the uncommitted local file (SDK docstring), so we only
        read it. This does NOT make the state safe — Modal's background commits
        will persist the local file within seconds anyway — it merely avoids
        making it worse; the admin-facing warning is the real safeguard."""
        names = registry_model_names(reload=reload)
        return (
            status_text,
            models_table_markdown() if reload else models_table_markdown_noreload(),
            gr.update(choices=names, value=(names[0] if names else None)),
            "",
        )

    def models_table_markdown_noreload():
        rows = ["| Model | Status | Size | Added |", "|---|---|---|---|"]
        for built_in in MODEL_REGISTRY:
            rows.append(f"| {built_in} | built-in | — | — |")
        for entry in read_model_registry_file()["models"]:
            if isinstance(entry, dict):
                rows.append(f"| {entry.get('name', '?')} | {entry.get('status', '?')} | — | — |")
        return "\n".join(rows)

    def _registry_write_failed(error, context):
        """Uniform outputs for a failed registry write. Distinguishes the ordinary
        case (local file was restored; state == last committed) from the
        uncertain case (commit AND undo failed) and never claims a state then."""
        if isinstance(error, RegistryStateUncertain):
            print(f"APERTURE_MODELS REGISTRY STATE UNCERTAIN ({context}): {error}", flush=True)
            return _mm_outputs(
                f"⚠️ **Registry state is UNCERTAIN** ({context}): the Volume commit failed and the "
                f"local undo also failed — {error}. A model may now appear *active* without having "
                "been confirmed. Please click **Rollback last change**, then **Refresh list**, "
                "and check the table before letting anyone generate with a new model.",
                reload=False,
            )
        return _mm_outputs(f"❌ {context}: {error}. Nothing was changed (registry restored).")

    def _find_entry(registry, name):
        for entry in registry["models"]:
            if isinstance(entry, dict) and entry.get("name") == name:
                return entry
        return None

    def activate_model(name, gpu_choice_value, admin_secret):
        """Generator: admin check → GPU test-load (same L4 variant the UI uses)
        → on success mark 'active' (dropdown picks it up on next page load).
        On failure mark 'failed' and keep the file so the admin can inspect/delete."""
        error = _admin_ok(admin_secret)
        if error:
            yield error, gr.update(), gr.update(), ""
            return
        name = (name or "").strip()
        if not name:
            yield "❌ Choose a model from the list first.", gr.update(), gr.update(), ""
            return
        try:
            config_volume.reload()
        except Exception:  # noqa: BLE001
            pass
        registry = read_model_registry_file()
        entry = _find_entry(registry, name)
        if entry is None:
            yield f"❌ '{name}' is not in the registry.", gr.update(), gr.update(), ""
            return
        if entry.get("kind") == "lora":
            # LoRAs need no GPU test-load: verification at download time is the
            # gate. "Activate" simply un-hides a hidden LoRA.
            if entry.get("status") == "active":
                yield f"ℹ️ LoRA '{name}' is already active.", gr.update(), gr.update(), ""
                return
            entry["status"] = "active"
            entry.pop("last_error", None)
            try:
                write_model_registry_file(registry)
            except Exception as error:  # noqa: BLE001
                yield _registry_write_failed(error, "Could not re-activate the LoRA")
                return
            yield _mm_outputs(f"✅ LoRA **{name}** is active again (reload the page to see it under Settings → LoRA).")
            return
        if entry.get("status") == "active":
            yield f"ℹ️ '{name}' is already active.", gr.update(), gr.update(), ""
            return
        # "testing" is allowed too: it is what remains if a previous attempt crashed.
        if entry.get("status") not in ("staged", "hidden", "failed", "testing"):
            yield f"❌ '{name}' has status '{entry.get('status')}' and cannot be activated.", gr.update(), gr.update(), ""
            return
        ckpt_path = str(entry.get("path") or "")

        # State machine: <previous> → "testing" → "active" (pass) | "failed" (fail).
        # The model is NEVER written as "active" before the GPU test has passed;
        # "testing" is not offered by load_model_registry, so users cannot select
        # it, and a crash mid-test leaves "testing" (re-activatable), never "active".
        previous_status = entry.get("status")
        entry["status"] = "testing"
        entry.pop("last_error", None)
        try:
            write_model_registry_file(registry)
        except Exception as error:  # noqa: BLE001
            yield _registry_write_failed(error, "Could not mark the model as testing")
            return

        started = _time.monotonic()
        selected_gpu = GPU_OPTIONS.get(gpu_choice_value, "L4")
        yield f"⏳ Test-loading **{name}** on {selected_gpu} … (cold start + load can take 1–3 minutes)", gr.update(), gr.update(), ""
        result = {"ok": False, "message": "no result"}
        try:
            worker = Model.with_options(
                gpu=selected_gpu, max_containers=1, scaledown_window=GPU_SCALEDOWN_SECONDS,
            )()
            call = worker.test_load.spawn(name, ckpt_path)
            while True:
                try:
                    result = call.get(timeout=10)
                    break
                except TimeoutError:
                    elapsed = int(_time.monotonic() - started)
                    if elapsed > 1500:
                        raise RuntimeError("test-load did not finish within 25 minutes")
                    yield f"⏳ Test-loading **{name}** … {elapsed} s elapsed", gr.update(), gr.update(), ""
        except Exception as error:  # noqa: BLE001
            result = {"ok": False, "message": f"{type(error).__name__}: {str(error)[:300]}"}

        # Re-read: the registry may have been changed meanwhile (all admin
        # mutations share one Gradio queue, but the download job runs elsewhere).
        try:
            config_volume.reload()
        except Exception:  # noqa: BLE001
            pass
        registry = read_model_registry_file()
        entry = _find_entry(registry, name)
        if entry is None:
            print(f"APERTURE_MODELS activation aborted: entry {name!r} disappeared during test", flush=True)
            yield _mm_outputs(
                f"⚠️ **{name}** was removed from the registry while the test ran "
                f"(test result: {'pass' if result.get('ok') else 'fail'}). Nothing was recorded."
            )
            return
        if entry.get("status") != "testing":
            print(f"APERTURE_MODELS activation aborted: entry {name!r} changed to {entry.get('status')!r} during test", flush=True)
            yield _mm_outputs(
                f"⚠️ **{name}** changed to status *{entry.get('status')}* while the test ran; "
                "its state was left as is."
            )
            return
        if result.get("ok"):
            entry["status"] = "active"
            entry["tested_utc"] = _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime())
            entry.pop("last_error", None)
        else:
            entry["status"] = "hidden" if previous_status == "hidden" else "failed"
            entry["last_error"] = str(result.get("message", ""))[:300]
        try:
            write_model_registry_file(registry)
        except RegistryStateUncertain as error:
            # Commit AND local undo failed: do NOT claim "testing" — the local file
            # may hold the unconfirmed result. Tell the admin plainly.
            yield _registry_write_failed(
                error, f"Test finished ({'pass' if result.get('ok') else 'fail'}) but saving the result failed"
            )
            return
        except Exception as error:  # noqa: BLE001
            # Ordinary failure: write_model_registry_file restored the local file,
            # so the registry really still says "testing" → not selectable; retry later.
            yield (f"❌ Test finished ({'pass' if result.get('ok') else 'fail'}) but the registry "
                   f"could not be saved: {error}. The model stays in *testing*; try again.",) + _mm_outputs("")[1:]
            return
        if result.get("ok"):
            print(f"APERTURE_MODELS activated name={name!r}", flush=True)
            yield _mm_outputs(
                f"✅ **{name}** passed ({result.get('seconds', '?')} s) and is now **active**. "
                "Reload the page to see it in the Model dropdown."
            )
        else:
            print(f"APERTURE_MODELS activation FAILED name={name!r}: {result.get('message')}", flush=True)
            yield _mm_outputs(
                f"❌ **{name}** failed the test-load and was marked *{entry['status']}*: {result.get('message')}"
            )

    def hide_model(name, admin_secret):
        error = _admin_ok(admin_secret)
        if error:
            return error, gr.update(), gr.update(), ""
        name = (name or "").strip()
        registry = read_model_registry_file()
        entry = _find_entry(registry, name)
        if entry is None:
            return _mm_outputs(f"❌ '{name}' is not in the registry.")
        if entry.get("status") != "active":
            return _mm_outputs(f"ℹ️ '{name}' is not active (status: {entry.get('status')}).")
        entry["status"] = "hidden"
        if registry.get("default") == name:
            registry["default"] = None
        try:
            write_model_registry_file(registry)
        except Exception as error:  # noqa: BLE001
            return _registry_write_failed(error, "Could not update the registry")
        return _mm_outputs(f"✅ **{name}** hidden. It stays on the Volume and can be re-activated.")

    def set_default_model(name, admin_secret):
        error = _admin_ok(admin_secret)
        if error:
            return error, gr.update(), gr.update(), ""
        name = (name or "").strip()
        registry = read_model_registry_file()
        if name in MODEL_REGISTRY:
            registry["default"] = None if name == DEFAULT_MODEL_NAME else name
        else:
            entry = _find_entry(registry, name)
            if entry is not None and entry.get("kind") == "lora":
                return _mm_outputs(f"❌ '{name}' is a LoRA; only a checkpoint can be the default model.")
            if entry is None or entry.get("status") != "active":
                return _mm_outputs(f"❌ Only an *active* model can be the default ('{name}' is not).")
            registry["default"] = name
        try:
            write_model_registry_file(registry)
        except Exception as error:  # noqa: BLE001
            return _registry_write_failed(error, "Could not update the registry")
        return _mm_outputs(f"✅ Default model is now **{name}** (applies on next page load).")

    def delete_model(name, admin_secret):
        """Remove a non-active registry entry and its staged checkpoint file."""
        error = _admin_ok(admin_secret)
        if error:
            return error, gr.update(), gr.update(), ""
        name = (name or "").strip()
        registry = read_model_registry_file()
        entry = _find_entry(registry, name)
        if entry is None:
            return _mm_outputs(f"❌ '{name}' is not in the registry.")
        if entry.get("status") == "active":
            return _mm_outputs(f"❌ Hide **{name}** first; active models cannot be deleted.")
        path = str(entry.get("path") or "")
        removed_file = False
        file_note = ""
        # The web container does NOT mount /models, so the file must be removed by
        # remove_model_file (a Modal function that mounts the Volume and enforces
        # containment where the paths really resolve). A refused/failed removal
        # keeps the registry entry so the admin sees the reason and can retry.
        if path:
            try:
                result = remove_model_file.remote(path, entry.get("kind") or "checkpoint")
            except Exception as error:  # noqa: BLE001
                return _mm_outputs(f"❌ Could not reach the file-removal job: {error}")
            if not result.get("ok"):
                return _mm_outputs(f"❌ File not deleted, entry kept: {result.get('message')}")
            removed_file = bool(result.get("removed"))
            # The removal job sets "note" when the outcome was not plain (e.g. the
            # commit failed and the deletion had to be confirmed against the
            # durable state). Show it - a non-plain outcome deserves a non-plain
            # message.
            file_note = str(result.get("note") or "")
        registry["models"] = [m for m in registry["models"] if m is not entry]
        if registry.get("default") == name:
            registry["default"] = None
        try:
            write_model_registry_file(registry)
        except Exception as error:  # noqa: BLE001
            return _registry_write_failed(error, "Checkpoint file handled but the registry could not be saved")
        return _mm_outputs(
            f"✅ **{name}** removed from the registry"
            + (" and its file deleted from the Volume." if removed_file else ".")
            + (f"\n\nℹ️ {file_note}" if file_note else "")
        )

    def rollback_registry(admin_secret):
        """Restore the newest models.json backup (written before every change)."""
        import glob as _glob
        import shutil as _shutil

        error = _admin_ok(admin_secret)
        if error:
            return error, gr.update(), gr.update(), ""
        try:
            config_volume.reload()
        except Exception:  # noqa: BLE001
            pass
        backups = sorted(_glob.glob(f"{MODEL_REGISTRY_PATH}.bak-*"))
        if not backups:
            return _mm_outputs("ℹ️ No registry backup exists yet.")
        newest = backups[-1]
        try:
            _shutil.copyfile(newest, MODEL_REGISTRY_PATH + ".tmp")
            _os.replace(MODEL_REGISTRY_PATH + ".tmp", MODEL_REGISTRY_PATH)
            _os.remove(newest)  # consumed, so a second rollback goes one step further back
            config_volume.commit()
        except Exception as error:  # noqa: BLE001
            return _mm_outputs(f"⚠️ Rollback failed: {error}. Registry state may be uncertain — "
                               "click Refresh list and check the table.", reload=False)
        return _mm_outputs(f"✅ Registry restored from backup `{_os.path.basename(newest)}`.")


    STUDIO_THEME = gr.themes.Base(
        primary_hue=gr.themes.colors.amber,
        secondary_hue=gr.themes.colors.slate,
        neutral_hue=gr.themes.colors.slate,
        font=[gr.themes.GoogleFont("Inter"), "system-ui", "sans-serif"],
        radius_size=gr.themes.sizes.radius_lg,
    ).set(
        body_background_fill_dark="#0b0d12",
        background_fill_primary_dark="#12161f",
        background_fill_secondary_dark="#171c27",
        block_background_fill_dark="#12161f",
        block_border_color_dark="#232a38",
        block_label_background_fill_dark="#171c27",
        block_label_text_color_dark="#8b93a7",
        block_title_text_color_dark="#8b93a7",
        body_text_color_dark="#e7eaf0",
        body_text_color_subdued_dark="#8b93a7",
        border_color_primary_dark="#232a38",
        input_background_fill_dark="#0e1117",
        input_border_color_dark="#232a38",
        input_border_color_focus_dark="#f5a524",
        button_primary_background_fill_dark="linear-gradient(180deg, #ffbf47, #f5a524)",
        button_primary_background_fill_hover_dark="linear-gradient(180deg, #ffc95e, #f7ad35)",
        button_primary_text_color_dark="#1a1200",
        button_primary_border_color_dark="#f5a524",
        button_secondary_background_fill_dark="#171c27",
        button_secondary_background_fill_hover_dark="#1f2532",
        button_secondary_text_color_dark="#e7eaf0",
        button_secondary_border_color_dark="#232a38",
        checkbox_background_color_selected_dark="#f5a524",
        checkbox_border_color_selected_dark="#f5a524",
        checkbox_label_background_fill_dark="#171c27",
        checkbox_label_background_fill_selected_dark="#2a2410",
        checkbox_label_border_color_selected_dark="#4a3a10",
        checkbox_label_text_color_selected_dark="#ffbf47",
        slider_color_dark="#f5a524",
        table_border_color_dark="#232a38",
        panel_background_fill_dark="#12161f",
        panel_border_color_dark="#232a38",
        accordion_text_color_dark="#e7eaf0",
        shadow_drop="none",
        shadow_drop_lg="none",
    )

    with gr.Blocks(
        title="Aperture Studio",
        theme=STUDIO_THEME,
        fill_width=True,
        css=GALLERY_CSS + STUDIO_CSS,
        head=LIGHTBOX_HEAD + STUDIO_HEAD,
        delete_cache=(
            600,
            7200,
        ),
    ) as demo:

        # ---------------- header: brand + always-visible Model / GPU ----------------
        with gr.Row(elem_id="studio_header", equal_height=False):
            gr.HTML(
                '<div class="st-brand">'
                '<div class="st-logo">&#9684;</div>'
                '<div><div class="st-name">Aperture Studio</div>'
                '<div class="st-sub">Photoreal SDXL &middot; Juggernaut Ragnarok &middot; RealVisXL '
                '&middot; CyberRealistic &middot; Bangla/English prompts &middot; Inpainting</div></div>'
                '</div>',
                elem_id="studio_brand",
            )

        # Keep selectors in their own row.  Gradio groups adjacent form controls
        # in an internal .form wrapper; separating that wrapper from the brand
        # prevents it from collapsing on wide desktop viewports.
        with gr.Row(elem_id="header_controls", equal_height=False):
            model_choice = gr.Dropdown(
                choices=list(load_model_registry().keys()),
                value=DEFAULT_MODEL_NAME,
                label="Model",
                interactive=True,
                elem_id="hdr_model",
                scale=1,
                min_width=0,
            )
            gpu_choice = gr.Dropdown(
                choices=list(GPU_OPTIONS.keys()),
                value="L4 | 24 GB | $0.80/h",
                label="GPU",
                interactive=True,
                elem_id="hdr_gpu",
                scale=1,
                min_width=0,
            )

        with gr.Row(elem_id="desktop_workspace"):

            # ============================ LEFT: controls ============================
            with gr.Column(scale=5, elem_id="desktop_controls"):

                with gr.Tabs(elem_id="main_tabs") as main_tabs:

                    # ---------------------------- Generate ----------------------------
                    with gr.Tab("✨ Generate", id="tab_generate"):
                        prompt = gr.Textbox(
                            label="Prompt",
                            lines=5,
                            placeholder="Describe the image... (Bangla or English)",
                            elem_id="prompt_box",
                        )

                        with gr.Row(elem_id="prompt_chips"):
                            auto_translate = gr.Checkbox(
                                value=True,
                                label="Auto-translate BN→EN",
                                elem_id="chip_translate",
                            )
                            realism_preset = gr.Checkbox(
                                value=False,
                                label="Realism preset",
                                elem_id="chip_realism",
                            )

                        negative_prompt = gr.Textbox(
                            label="Negative Prompt",
                            lines=2,
                            value="",
                            elem_id="negative_box",
                        )

                        mode = gr.Radio(
                            choices=[
                                "Fast",
                                "Highest Quality",
                                "Ultra Realistic",
                            ],
                            value="Fast",
                            label="Mode",
                            info="≈ 12 s · 30 s · 45 s per image  —  Ultra = HQ + Hires Refine + Realism preset",
                            elem_id="mode_radio",
                        )

                        with gr.Row():
                            seed = gr.Number(
                                value=-1,
                                precision=0,
                                label="Seed (-1 = random)",
                            )
                            image_count = gr.Slider(
                                minimum=1,
                                maximum=4,
                                value=2,
                                step=1,
                                label="Images",
                            )

                        generate_button = gr.Button(
                            "Generate",
                            variant="primary",
                            elem_id="generate_button",
                        )

                        # ---- ⚙ Settings (rarely changed) ----
                        with gr.Accordion("⚙  Settings  ·  sampler", open=False, elem_id="acc_settings"):
                            sampler = gr.Dropdown(
                                choices=[
                                    "DPM++ 2M SDE Karras",
                                    "DPM++ 2M Karras",
                                    "DPM++ 2M SDE",
                                    "DPM++ 2M",
                                    "Euler",
                                    "Euler a",
                                ],
                                value="DPM++ 2M SDE Karras",
                                label="Sampler / Scheduler",
                                interactive=True,
                            )
                            with gr.Row():
                                lora_choice = gr.Dropdown(
                                    choices=["None"],
                                    value="None",
                                    label="LoRA (optional)",
                                    info="Adapters added via Models · admin. Applied to this session's generations.",
                                    interactive=True,
                                    elem_id="lora_choice",
                                    scale=3,
                                )
                                lora_strength = gr.Slider(
                                    minimum=0.0, maximum=1.5, step=0.05, value=0.8,
                                    label="LoRA strength", elem_id="lora_strength", scale=2,
                                )
                            wake_gpu = gr.Checkbox(
                                value=True,
                                label="Wake GPU when the page opens",
                                info=(
                                    "Starts the GPU in the background while you type, so the first "
                                    "image is ready sooner (≈ $0.07 if you then don't generate)"
                                ),
                                elem_id="wake_gpu",
                            )

                        # ---- 🎛 Advanced ----
                        with gr.Accordion(
                            "🎛  Advanced  ·  size, steps, CFG, upscale, refine",
                            open=False,
                            elem_id="acc_advanced",
                        ):

                            aspect_ratio = gr.Radio(
                                choices=[
                                    "Custom",
                                    "Portrait 3:4",
                                    "Square 1:1",
                                    "Landscape 4:3",
                                ],
                                value="Custom",
                                label="Aspect Ratio Shortcut",
                                info="Keeps roughly the same pixel count; Width/Height stay editable.",
                            )

                            swap_dimensions_button = gr.Button(
                                "↔ Swap Width / Height",
                                variant="secondary",
                                size="sm",
                            )

                            with gr.Row():

                                width = gr.Number(
                                    value=768,
                                    precision=0,
                                    minimum=256,
                                    maximum=1536,
                                    label="Width",
                                )

                                height = gr.Number(
                                    value=1024,
                                    precision=0,
                                    minimum=256,
                                    maximum=1536,
                                    label="Height",
                                )

                            with gr.Row():

                                main_steps = gr.Number(
                                    value=20,
                                    precision=0,
                                    minimum=1,
                                    maximum=100,
                                    label="Main Steps",
                                )

                                cfg = gr.Number(
                                    value=3.5,
                                    precision=2,
                                    minimum=1.0,
                                    maximum=15.0,
                                    label="CFG Scale",
                                )

                            with gr.Row():

                                use_fixed_vae = gr.Checkbox(
                                    value=False,
                                    visible=False,
                                    label="VAE fp16-fix",
                                    info="Alternative VAE for colour/contrast and minor artifacts",
                                )
                                hires_refine = gr.Checkbox(
                                    value=False,
                                    label="Hires Refine",
                                    info=(
                                        "After upscaling, re-renders skin, hair and fabric "
                                        "texture with the model (slower, more realistic)"
                                    ),
                                )
                                refine_strength = gr.Slider(
                                    minimum=0.10,
                                    maximum=0.60,
                                    step=0.05,
                                    value=0.30,
                                    label="Refine Strength",
                                    info="0.25–0.35 recommended",
                                )
                                refine_steps = gr.Slider(
                                    minimum=6,
                                    maximum=30,
                                    step=1,
                                    value=12,
                                    label="Refine Steps",
                                )
                                upscale_factor = gr.Number(
                                    value=1.0,
                                    precision=2,
                                    minimum=1.0,
                                    maximum=4.0,
                                    label="Upscale ×",
                                    info="1.0 = off",
                                )

                                detail_steps = gr.Number(
                                    value=8,
                                    precision=0,
                                    minimum=1,
                                    maximum=50,
                                    label="Detailer Steps",
                                )

                        # ---- 👤 Detailer (off by default, folded) ----
                        with gr.Accordion(
                            "👤  Detailer  ·  face / hand",
                            open=False,
                            elem_id="acc_detailer",
                        ):

                            with gr.Row():

                                face_detailer = gr.Checkbox(
                                    value=False,
                                    label="Face Detailer",
                                )

                                hand_detailer = gr.Checkbox(
                                    value=False,
                                    label="Hand Detailer",
                                )

                            face_prompt = gr.Textbox(
                                label="Face Detail Prompt",
                                lines=2,
                                elem_id="face_prompt_box",
                                visible=False,
                                value=(
                                    "realistic youthful adult face, "
                                    "neutral natural skin tone, "
                                    "fine pores, subtle skin microtexture, "
                                    "realistic eyes, natural lips, "
                                    "minimal makeup, "
                                    "true-to-life photography"
                                ),
                            )

                            hand_prompt = gr.Textbox(
                                label="Hand Detail Prompt",
                                lines=2,
                                elem_id="hand_prompt_box",
                                visible=False,
                                value=(
                                    "realistic human hands, "
                                    "five natural fingers, "
                                    "correct hand anatomy, "
                                    "natural skin texture"
                                ),
                            )

                            with gr.Row():

                                face_confidence = gr.Slider(
                                    0.10,
                                    0.90,
                                    value=0.30,
                                    step=0.05,
                                    label="Face Confidence",
                                    visible=False,
                                )

                                hand_confidence = gr.Slider(
                                    0.10,
                                    0.90,
                                    value=0.30,
                                    step=0.05,
                                    label="Hand Confidence",
                                    visible=False,
                                )

                            detail_strength = gr.Slider(
                                0.10,
                                0.50,
                                value=0.20,
                                step=0.05,
                                label="Detailer Strength",
                            )

                        previous_mode_state = gr.State(value=mode.value)

                    # ----------------------------- Inpaint -----------------------------
                    with gr.Tab("🖌️ Inpaint", id="tab_inpaint"):
                        gr.Markdown(
                            "Upload an image **or** select one in the gallery and send it here → "
                            "paint the area to change with the brush → describe what should appear there → **Inpaint**. "
                            "Only the painted area is regenerated; the rest of the image stays pixel-identical. "
                            "Results appear in *Generated Images* (same download / zoom viewer). "
                            "Model, GPU, Sampler, Auto-translate and Realism preset come from the Generate tab / header.",
                            elem_id="inpaint_help",
                        )
                        inpaint_editor = gr.ImageEditor(
                            label="Image + mask (draw with the brush)",
                            type="pil",
                            sources=["upload", "clipboard"],
                            brush=gr.Brush(
                                colors=["#ffffff"],
                                default_color="#ffffff",
                                color_mode="fixed",
                                default_size=40,
                            ),
                            eraser=gr.Eraser(default_size=40),
                            layers=True,
                            transforms=[],
                            height=640,
                            elem_id="inpaint_editor",
                        )
                        send_to_inpaint = gr.Button(
                            "⬆ Send selected gallery image to Inpaint",
                            size="sm",
                        )
                        inpaint_prompt = gr.Textbox(
                            label="Inpaint Prompt (Bangla / English)",
                            lines=3,
                            placeholder="Describe what should appear in the painted area...",
                            elem_id="inpaint_prompt_box",
                        )
                        inpaint_negative = gr.Textbox(
                            label="Inpaint Negative Prompt",
                            lines=2,
                            elem_id="inpaint_negative_box",
                        )
                        inpaint_strength = gr.Slider(
                            minimum=0.2,
                            maximum=1.0,
                            step=0.05,
                            value=0.75,
                            label="Strength",
                            info="0.35–0.5 = change colour/texture (keeps shape) · 0.75–1.0 = new object/content",
                        )
                        with gr.Row():
                            inpaint_blur = gr.Slider(
                                minimum=0, maximum=48, step=1, value=12,
                                label="Mask Blur (px)",
                            )
                            inpaint_padding = gr.Slider(
                                minimum=0, maximum=256, step=8, value=64,
                                label="Context Padding (px)",
                            )
                        with gr.Row():
                            inpaint_steps = gr.Number(
                                value=34, precision=0, minimum=8, maximum=60,
                                label="Steps",
                            )
                            inpaint_cfg = gr.Number(
                                value=4.0, precision=1, minimum=1.0, maximum=15.0,
                                label="CFG",
                            )
                        with gr.Row():
                            inpaint_seed = gr.Number(
                                value=-1, precision=0, label="Seed (-1 = Random)",
                            )
                            inpaint_count = gr.Slider(
                                minimum=1, maximum=4, step=1, value=1,
                                label="Variations",
                            )
                        with gr.Row():
                            inpaint_refine = gr.Checkbox(
                                value=False,
                                label="Hires Refine (painted area only)",
                            )
                            inpaint_refine_strength = gr.Slider(
                                minimum=0.1, maximum=0.6, step=0.05, value=0.25,
                                label="Refine Strength",
                            )
                        inpaint_button = gr.Button(
                            "🖌️ Inpaint",
                            variant="primary",
                            elem_id="inpaint_button",
                        )
                        inpaint_progress = gr.HTML(
                            value="",
                            elem_id="inpaint_progress",
                        )

                # ---- 🔐 Account (own section, independent of generation settings) ----
                with gr.Accordion("🔐  Account  ·  change password", open=False, elem_id="acc_account"):
                    gr.Markdown(
                        "Changing the password requires the **current password** *and* the "
                        "**admin secret**. Every signed-in device (including this one) is "
                        "signed out and asked for the new password.",
                        elem_id="pw_help",
                    )
                    with gr.Row():
                        pw_current = gr.Textbox(
                            label="Current password", type="password", elem_id="pw_current",
                        )
                        pw_secret = gr.Textbox(
                            label="Admin secret", type="password", elem_id="pw_secret",
                        )
                    with gr.Row():
                        pw_new = gr.Textbox(
                            label="New password", type="password", elem_id="pw_new",
                        )
                        pw_confirm = gr.Textbox(
                            label="Confirm new password", type="password", elem_id="pw_confirm",
                        )
                    pw_button = gr.Button(
                        "Change password", size="sm", elem_id="pw_change_btn",
                    )
                    pw_status = gr.Markdown("", elem_id="pw_status")

                with gr.Accordion("🧩  Models  ·  admin", open=False, elem_id="acc_models"):
                    gr.Markdown(
                        "Add an SDXL checkpoint from **huggingface.co** or **civitai.com**. "
                        "It is downloaded to a staging folder, verified and listed as *staged*; "
                        "it only becomes selectable after activation. Viewing the list is open; "
                        "every **change** (download, key) needs the **admin secret**.",
                        elem_id="mm_help",
                    )
                    mm_table = gr.Markdown(models_table_markdown(), elem_id="mm_table")
                    mm_refresh_btn = gr.Button("Refresh list", size="sm", elem_id="mm_refresh_btn")
                    mm_kind = gr.Radio(
                        choices=["Checkpoint", "LoRA"], value="Checkpoint", label="What are you adding?",
                        info="Checkpoint = full SDXL model (staged → Test & activate). LoRA = small adapter, usable right after verification.",
                        elem_id="mm_kind",
                    )
                    with gr.Row():
                        mm_url = gr.Textbox(
                            label="File URL (.safetensors)", elem_id="mm_url", scale=3,
                        )
                        mm_name = gr.Textbox(
                            label="Display name", elem_id="mm_name", scale=2,
                        )
                    with gr.Row():
                        mm_secret = gr.Textbox(
                            label="Admin secret", type="password", elem_id="mm_secret",
                        )
                        mm_stage_btn = gr.Button(
                            "Download & verify", size="sm", variant="primary", elem_id="mm_stage_btn",
                        )
                    mm_status = gr.Markdown("", elem_id="mm_status")
                    with gr.Row():
                        mm_civitai_key = gr.Textbox(
                            label="Civitai API key (only needed for civitai.com links)",
                            type="password", elem_id="mm_civitai_key", scale=3,
                        )
                        mm_save_key_btn = gr.Button("Save key", size="sm", elem_id="mm_save_key_btn")
                    gr.Markdown(
                        "**Manage a registered model.** *Test & activate* loads it on the GPU and "
                        "renders a small test image; only a passing model becomes selectable. "
                        "*Rollback* restores the registry to its state before the last change.",
                        elem_id="mm_manage_help",
                    )
                    with gr.Row():
                        _mm_names = registry_model_names()
                        mm_select = gr.Dropdown(
                            choices=_mm_names, value=(_mm_names[0] if _mm_names else None),
                            label="Registered model", elem_id="mm_select", scale=3,
                        )
                        mm_activate_btn = gr.Button(
                            "Test & activate", size="sm", variant="primary", elem_id="mm_activate_btn",
                        )
                    with gr.Row():
                        mm_hide_btn = gr.Button("Hide", size="sm", elem_id="mm_hide_btn")
                        mm_default_btn = gr.Button("Set as default", size="sm", elem_id="mm_default_btn")
                        mm_delete_btn = gr.Button("Delete (non-active)", size="sm", elem_id="mm_delete_btn")
                        mm_rollback_btn = gr.Button("Rollback last change", size="sm", elem_id="mm_rollback_btn")

            # ============================ RIGHT: results ============================
            with gr.Column(scale=7, elem_id="desktop_output"):

                progress_display = gr.HTML(
                    value="",
                    elem_id="progress_display",
                )

                gallery = gr.Gallery(
                    label="Generated Images",
                    columns=2,
                    height="auto",
                    object_fit="contain",
                    format="png",
                    type="filepath",
                    interactive=False,
                    show_download_button=False,
                    elem_id="generated_gallery",
                )

                with gr.Row(elem_id="gallery_actions"):
                    download_original = gr.DownloadButton(
                        label="⤓ Download selected original PNG",
                        value=None,
                        interactive=False,
                        elem_id="download_original_btn",
                        size="sm",
                    )

                    # Desktop-only: opens the Gradio preview instead of the custom lightbox.
                    lightbox_open = gr.Button(
                        "Classic preview",
                        elem_id="lightbox_open_btn",
                        size="sm",
                    )

                # Hidden (CSS) file component: renders an <a href> to the
                # selected original PNG so the desktop lightbox can load it.
                original_file = gr.File(
                    label="original",
                    value=None,
                    interactive=False,
                    elem_id="original_file_link",
                )

                generation_info = gr.Textbox(
                    label="Seeds · settings · translator",
                    lines=3,
                    max_lines=30,
                    elem_id="generation_info_box",
                )

        # ======================= EVENT WIRING (unchanged logic) =======================

        mode.change(
            fn=apply_preset,
            inputs=[mode, previous_mode_state, hires_refine, realism_preset],
            outputs=[
                width,
                height,
                main_steps,
                cfg,
                upscale_factor,
                detail_steps,
                hires_refine,
                realism_preset,
                previous_mode_state,
            ],
            queue=False,
        )

        aspect_ratio.input(
            fn=apply_aspect_shortcut,
            inputs=[
                aspect_ratio,
                width,
                height,
            ],
            outputs=[
                width,
                height,
            ],
            queue=False,
        )

        swap_dimensions_button.click(
            fn=swap_width_height,
            inputs=[
                width,
                height,
                aspect_ratio,
            ],
            outputs=[
                width,
                height,
                aspect_ratio,
            ],
            queue=False,
        )

        width.input(
            fn=reset_aspect_shortcut,
            inputs=None,
            outputs=aspect_ratio,
            queue=False,
        )

        height.input(
            fn=reset_aspect_shortcut,
            inputs=None,
            outputs=aspect_ratio,
            queue=False,
        )

        mode.change(
            fn=reset_aspect_shortcut,
            inputs=None,
            outputs=aspect_ratio,
            queue=False,
        )

        face_detailer.change(
            fn=toggle_face_detailer_controls,
            inputs=face_detailer,
            outputs=[
                face_prompt,
                face_confidence,
            ],
            queue=False,
        )

        hand_detailer.change(
            fn=toggle_hand_detailer_controls,
            inputs=hand_detailer,
            outputs=[
                hand_prompt,
                hand_confidence,
            ],
            queue=False,
        )

        send_to_inpaint.click(
            fn=send_original_to_inpaint,
            inputs=original_file,
            outputs=inpaint_editor,
            queue=False,
        )

        # Shrink big uploads/pastes right away (mobile photos are 3000-4000 px).
        inpaint_editor.upload(
            fn=shrink_editor_value,
            inputs=inpaint_editor,
            outputs=inpaint_editor,
            queue=False,
        )

        inpaint_button.click(
            fn=inpaint_stream,
            inputs=[
                inpaint_editor,
                inpaint_prompt,
                inpaint_negative,
                inpaint_strength,
                inpaint_blur,
                inpaint_padding,
                inpaint_steps,
                inpaint_cfg,
                inpaint_seed,
                inpaint_count,
                inpaint_refine,
                inpaint_refine_strength,
                gpu_choice,
                sampler,
                auto_translate,
                realism_preset,
                model_choice,
            ],
            outputs=[
                gallery,
                generation_info,
                progress_display,
                inpaint_progress,
            ],
            concurrency_limit=1,
            show_progress="minimal",
        )

        def selected_original_download_both(
            request: gr.Request,
            evt: gr.SelectData,
        ):
            path = selected_original_download(request, evt)
            return gr.DownloadButton(value=path, interactive=bool(path)), path

        gallery.select(
            fn=selected_original_download_both,
            inputs=None,
            outputs=[download_original, original_file],
            queue=False,
        )

        lightbox_open.click(
            fn=None,
            inputs=None,
            outputs=None,
            js="() => { if (window.__jugLightbox) { window.__jugLightbox.openClassic(); } }",
        )

        generate_button.click(
            fn=generate_stream,
            inputs=[
                prompt,
                negative_prompt,
                mode,
                gpu_choice,
                sampler,
                auto_translate,
                width,
                height,
                main_steps,
                cfg,
                upscale_factor,
                detail_steps,
                seed,
                image_count,
                face_detailer,
                face_prompt,
                face_confidence,
                hand_detailer,
                hand_prompt,
                hand_confidence,
                detail_strength,
                hires_refine,
                refine_strength,
                refine_steps,
                realism_preset,
                use_fixed_vae,
                model_choice,
            ],
            outputs=[
                gallery,
                generation_info,
                progress_display,
            ],
            concurrency_limit=1,
            show_progress="minimal",
        )

        wake_gpu.change(
            fn=None,
            inputs=wake_gpu,
            outputs=None,
            js="(v) => { try { localStorage.setItem('aps_wake', v ? 'on' : 'off'); } catch (e) {} }",
        )

        # LoRA controls → per-session store (Generate's input list stays unchanged).
        lora_choice.change(
            fn=set_session_lora, inputs=[lora_choice, lora_strength], outputs=None, queue=False,
        )
        lora_strength.release(
            fn=set_session_lora, inputs=[lora_choice, lora_strength], outputs=None, queue=False,
        )
        demo.load(fn=refresh_lora_choices, inputs=None, outputs=[lora_choice], queue=False)

        demo.load(
            fn=prewarm_gpu,
            inputs=[gpu_choice, wake_gpu],
            outputs=[wake_gpu],
            js="(g, w) => [g, (function () { try { return localStorage.getItem('aps_wake') !== 'off'; } catch (e) { return true; } })()]",
            queue=False,
        )

        def refresh_model_choices(current_value):
            """Page-open hook: pick up models registered since this container started
            and pre-select the admin-chosen default (falls back to the built-in)."""
            choices = list(load_model_registry(reload_volume=True).keys())
            default = registry_default_model()
            value = default if default in choices else DEFAULT_MODEL_NAME
            return gr.update(choices=choices, value=value)

        demo.load(
            fn=refresh_model_choices,
            inputs=[model_choice],
            outputs=[model_choice],
            queue=False,
        )

        pw_button.click(
            fn=change_password,
            inputs=[pw_current, pw_secret, pw_new, pw_confirm],
            outputs=[pw_status, pw_current, pw_secret, pw_new, pw_confirm],
            queue=False,
        )

        # Model Manager: EVERY handler that writes /config/models.json or the
        # Civitai key runs on ONE shared queue ("model_manager", limit 1), so
        # registry mutations are serialized and never overlap each other or a
        # running download/test. It is separate from the Generate/Inpaint queues,
        # so a long download never blocks users. Read-only refresh stays unqueued.
        _MM_QUEUE = {"concurrency_limit": 1, "concurrency_id": "model_manager"}
        mm_stage_btn.click(
            fn=stage_model,
            inputs=[mm_url, mm_name, mm_kind, mm_secret],
            outputs=[mm_status, mm_table, mm_select, mm_secret],
            **_MM_QUEUE,
        )
        mm_refresh_btn.click(
            fn=refresh_models_table,
            inputs=None,
            outputs=[mm_table, mm_select],
            queue=False,
        )
        # Page open: the admin dropdown's choices are frozen at Blocks-build time
        # (one build per web container), so refresh them like the main Model dropdown.
        demo.load(
            fn=refresh_mm_select,
            inputs=None,
            outputs=[mm_select],
            queue=False,
        )
        mm_save_key_btn.click(
            fn=save_civitai_key,
            inputs=[mm_civitai_key, mm_secret],
            outputs=[mm_status, mm_civitai_key, mm_secret],
            **_MM_QUEUE,
        )
        mm_activate_btn.click(
            fn=activate_model,
            inputs=[mm_select, gpu_choice, mm_secret],
            outputs=[mm_status, mm_table, mm_select, mm_secret],
            **_MM_QUEUE,
        )
        mm_hide_btn.click(
            fn=hide_model,
            inputs=[mm_select, mm_secret],
            outputs=[mm_status, mm_table, mm_select, mm_secret],
            **_MM_QUEUE,
        )
        mm_default_btn.click(
            fn=set_default_model,
            inputs=[mm_select, mm_secret],
            outputs=[mm_status, mm_table, mm_select, mm_secret],
            **_MM_QUEUE,
        )
        mm_delete_btn.click(
            fn=delete_model,
            inputs=[mm_select, mm_secret],
            outputs=[mm_status, mm_table, mm_select, mm_secret],
            **_MM_QUEUE,
        )
        mm_rollback_btn.click(
            fn=rollback_registry,
            inputs=[mm_secret],
            outputs=[mm_status, mm_table, mm_select, mm_secret],
            **_MM_QUEUE,
        )

        demo.queue(
            default_concurrency_limit=1
        )


    # ========================================================
    # HTTP BASIC AUTH
    # ========================================================

    fastapi_app = FastAPI()

    @fastapi_app.middleware("http")
    async def basic_auth(
        request: Request,
        call_next,
    ):

        header = request.headers.get(
            "authorization",
            "",
        )

        valid = False

        if header.startswith("Basic "):

            try:

                decoded = (
                    base64.b64decode(
                        header[6:]
                    )
                    .decode("utf-8")
                )

                username, password = (
                    decoded.split(":", 1)
                )

                valid = _check_login(username, password)

            except Exception:
                valid = False

        path = request.url.path
        now = int(_time.time())
        cookie = request.cookies.get(SESSION_COOKIE)
        token_ts = _session_token_ts(cookie) if cookie else None
        session_active = token_ts is not None and (now - token_ts) <= SESSION_IDLE_SECONDS

        if path == "/auth/ping":
            # Heartbeat: lets every open page notice a password change or an idle timeout.
            # Never refreshes the session and never clears the cookie.
            if not valid:
                reason = "invalid"
            elif cookie and not session_active:
                reason = "expired"
            elif not cookie:
                # Valid credentials but no session cookie (fresh tab after a
                # container restart, cookie cleared, …): not an idle timeout.
                reason = "no-session"
            else:
                reason = "ok"
            return Response(
                status_code=204 if reason == "ok" else 401,
                headers={"Cache-Control": "no-store", "X-Auth-Reason": reason},
            )

        if not valid:

            return Response(
                status_code=401,
                headers={
                    "WWW-Authenticate":
                    'Basic realm="Aperture Studio"'
                },
            )

        if cookie is not None and not session_active:
            # Idle for more than SESSION_IDLE_SECONDS (or a stale/foreign cookie):
            # drop the cookie and make the browser ask for the password again.
            print("APERTURE_AUTH session expired -> re-login required", flush=True)
            response = Response(
                status_code=401,
                headers={
                    "WWW-Authenticate": 'Basic realm="Aperture Studio"',
                    "Cache-Control": "no-store",
                },
            )
            response.delete_cookie(SESSION_COOKIE, path="/")
            return response

        # Behind an allow-listed reverse proxy, restore the public host so Gradio
        # builds file/download URLs on that domain instead of the .modal.run host
        # (which the browser cannot load cross-origin without credentials).
        public_host = request.headers.get("x-aperture-host", "").strip().lower()
        if public_host in PUBLIC_PROXY_HOSTS:
            request.scope["headers"] = [
                (name, value)
                for name, value in request.scope["headers"]
                if name not in (b"x-forwarded-host", b"x-forwarded-proto")
            ] + [
                (b"x-forwarded-host", public_host.encode("ascii")),
                (b"x-forwarded-proto", b"https"),
            ]

        response = await call_next(request)

        # Fresh login (no cookie) or active session: (re)issue the sliding cookie.
        if cookie is None or _counts_as_activity(path):
            response.set_cookie(
                SESSION_COOKIE,
                _session_token(now),
                max_age=SESSION_IDLE_SECONDS + 60,
                path="/",
                httponly=True,
                secure=True,
                samesite="lax",
            )
        return response

    return gr.mount_gradio_app(
        fastapi_app,
        demo,
        path="/",
        show_error=True,
    )
