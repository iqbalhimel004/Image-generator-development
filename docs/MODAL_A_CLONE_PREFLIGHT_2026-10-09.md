# Modal B -> Modal A independent Aperture Studio clone: verified preflight

Status: **READ-ONLY PREFLIGHT COMPLETED; CLONE NOT STARTED**.
Recorded: 2026-10-09 (Bangladesh local date).
Evidence: [GitHub Actions run 37825258215](https://github.com/iqbalhimel004/Image-generator-development/actions/runs/37825258215), manual dispatch, successful inspection job 113476351483.
Repo checkpoint for the inspection: `ec42a9ca3ae04e24008fce84ac5f886f27eefa44`.
Source application deployment on B is v57, deployed 2026-09-22 11:43:43 UTC by `iqbal-himel018`, recorded commit `6d1f276*` (truncated by Modal).

## Non-negotiable operational constraints

1. **Modal B is production and must remain unchanged**. No source-app deploy, stop, restart, secret change, write, delete, upload, or Volume mutation in workspace B. Only read-only metadata and file downloads are permitted.
2. **Modal A is the clone target**. User does not require preservation of Modal A's old files, but A identity must be independently validated before any writes.
3. The objective is two independently functional web apps, with separate Modal workspaces, Volumes, Secrets, GPU allocation, billing and URLs. The public Cloudflare domain remains pointed at B; changing routing is out of scope.
4. User prefers fresh downloads of public SDXL checkpoints to A when reproducible. Prefer reusing A's extant Juggernaut only if validated with a cryptographic digest against B or another trusted, matching exact checkpoint. Exact model variants must be pinned.
5. Mainline existing deployment workflow `.github/workflows/modal.yml` runs `jobs/current.sh` on changes under `jobs/**`, `app/**`, or to that workflow itself; `jobs/current.sh` currently deploys to B. **Never merge changes to these watched paths casually.** Any future clone workflow must be new, manual-only, and separate (e.g. `migration/**`, `.github/workflows/modal-a-*.yml`).
6. GitHub write and Modal A mutation are separate approval gates. Do not run migration or populate volumes merely because this documentation has been merged.
7. Never expose token values, model API keys, credentials, `auth.json`, `session.key`, or arbitrary config file contents in GitHub logs, PRs or chat.

## Profile identity and live inventory

The GitHub-runner credential profiles `account-a` and `account-b` were both accepted at run time. They are **profiles**, not themselves proofs of workspace identity. Resource creation metadata attributes A's primary model Volume to `iqbalhimel004` and B's Volumes to `iqbal-himel018`.

| Evidence | Modal A: iqbalhimel004 | Modal B: iqbal-himel018 |
| --- | --- | --- |
| `modal app list --env main --json` | `[]` (no currently listed app) | `juggernaut-ragnarok-web`, state deployed |
| `modal app history` for target app | No app of that name in main | latest `v57`, 2026-09-22 |
| `juggernaut-models` Volume | present | present |
| `juggernaut-backups` Volume | present | present |
| `aperture-config` Volume | **absent** | present |
| `modal secret list --env main --json` | `[]` | `civitai` and `gemini-api-key` |
| `juggernaut-models:/checkpoints` | absent | present |
| `juggernaut-models:/loras` | absent | present |
| `juggernaut-models:/adetailer` | present | present |

The inspection job concluded green. Notices about missing A paths and history are genuine negative inventory results, not fatal CLI failure. The GitHub Actions Node.js compatibility warning is independent of model migration.

## Source/target model file inventory

Counts and sizes below are Modal CLI inventory, **not checksums**:

| Relative path in `juggernaut-models` | A bytes | B bytes |
| --- | ---: | ---: |
| `juggernautXL_ragnarokBy.safetensors` | 7,105,350,162 | 7,105,350,162 |
| `checkpoints/RealVisXL_V5.0_fp16.safetensors` | absent | 6,938,065,488 |
| `checkpoints/CyberRealisticXLPlay_V10.0_FP16.safetensors` | absent | 6,938,041,288 |
| `loras/Detail_Tweaker_XL.safetensors` | absent | 228,452,344 |
| `adetailer/face_yolov9c.pt` | present | 51,648,019 |
| `adetailer/hand_yolov9c.pt` | present | 51,633,747 |

B also has `sdxl-vae-fp16-fix/`, `outputs/`, and `checkpoints/staging/`. The preflight did NOT recursively inventory their contents, and did not parse B's model registry. Do not assume these directories are empty or disposable.

B's `aperture-config` contains sensitive `auth.json`, `session.key`, `civitai_api_key`, and model registry `models.json` plus backups. A has no equivalent config Volume. Rebuild A's independent credentials/session key. Read B `models.json` only with a strict safe-field extractor (name, kind, status, relative path, expected checksum) if needed; no raw output.

B source path on its model Volume is `juggernaut_app.py` (277,910 bytes). The repository `app/juggernaut_app.py` Git tree records 277,910 bytes. The identical size alone does not prove byte identity. Verify SHA-256 or source provenance before reusing it as the canonical clone.

## Required implementation and approval stages

### Stage 1 — complete

Manual read-only preflight via `.github/workflows/modal-clone-preflight.yml` (merged PR #17). No Modal A or B mutation.

### Stage 2 — read-only source manifest

1. Identify **exact** target workspace and environment before any mutation, not by profile nickname alone.
2. Acquire or compute cryptographic digests for the available A and B Juggernaut checkpoint (or verify A against a trusted upstream digest). Model file sizes alone are insufficient.
3. Confirm official/publisher-hosted exact download URLs and version-pinned digests for RealVisXL, CyberRealistic XL, Detail Tweaker XL, and any required VAE/ADetailer files. Do not trust unrelated similarly named models.
4. Safely extract non-secret registry metadata from B to preserve active/default models and LoRA; do not dump private config or API credentials.
5. Confirm A has GPU access and enough budget and that GitHub Actions can access the A profile. Confirm intended A web URL.
6. Test the migration script locally/offline where possible; fail closed on missing models/digests/credential prerequisites.

### Stage 3 — user-approved Modal A changes ONLY

1. Create A's missing `aperture-config` Volume and only the needed A-scoped Secrets (e.g., `gemini-api-key`). Do **not** copy credentials from B to a log or to GitHub.
2. Create/verify independent A authentication; fail closed rather than exposing built-in fallback credentials.
3. Retain A's existing Juggernaut if its digest matches. Otherwise download a trusted exact version on **A**. Fresh-download and hash-verify the other models directly into A's `juggernaut-models` using a Modal A CPU job to avoid limited GitHub-runner disk space. Commit the Volume only after complete validation.
4. Restore/safely reconstruct registry metadata and auxiliary model assets on A, retaining exact selected versions.
5. Deploy **only** `app/juggernaut_app.py` to Modal A's `main` environment. No B deploy or container restart.
6. Test authenticated UI, image generation with all models, Bangla translation, model manager, LoRA, inpaint, downloads, GPU snapshots, and actual A billing attribution.
7. Verify B's app remains deployed and its inventory unchanged.

### Stage 4 — closeout

Document exact A deployment URL, app version, file hashes, status of tests, independent account billing, restoration steps, and any unresolved differences. Do not update Cloudflare production routing.

## Important safety observations

- The app source resolves `modal.Secret.from_name("gemini-api-key")`; Modal A currently has zero Secrets, so an unchecked clone deployment can fail.
- Modal B's active model registry may include user-managed models that are not declared among built-in `MODEL_REGISTRY`; preserve semantic parity, not just the three built-in dropdown entries.
- Existing app code includes legacy built-in authentication fallback logic. Do not serve A publicly until authentication is independently established and validated.
- Some application image dependencies remain unpinned. A fresh build and GPU snapshot may expose compatibility failures, so keep all changes on A and verify before announcing success.
- Read-only inspection alone cannot confirm A's separate $30 credit entitlement, GPU capacity, completed download integrity, or end-to-end feature parity.
