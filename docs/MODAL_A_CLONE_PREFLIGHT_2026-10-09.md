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

## 2026-10-09 verified checksum and registry addendum — SUCCESS

Evidence: [manual read-only source manifest run 37829108537](https://github.com/iqbalhimel004/Image-generator-development/actions/runs/37829108537), successful job 113489523996; workflow code at GitHub main `4b8d4df90b266720771bca1bcb6232a339b8370a`. Runtime was 10m46s. Both profile identity guards PASSED.

| File (profile) | Exact bytes | Measured SHA-256 |
| --- | ---: | --- |
| A `juggernautXL_ragnarokBy.safetensors` | 7,105,350,162 | `dd08fa32f98d05a2443ca1419e46df1575a0811f6e3b246d9dd47ff20f5eb66a` |
| B `juggernautXL_ragnarokBy.safetensors` | 7,105,350,162 | `dd08fa32f98d05a2443ca1419e46df1575a0811f6e3b246d9dd47ff20f5eb66a` |
| B `loras/Detail_Tweaker_XL.safetensors` | 228,452,344 | `0d9bd1b873a7863e128b4672e3e245838858f71469a3cec58123c16c06f83bd7` |
| B `juggernaut_app.py` | 277,910 | `0b87310b1717f753ab2b39e940ee03efbb1cbbaa76d52b58ec42d9ce741dec76` |
| GitHub `app/juggernaut_app.py` | 277,910 (prior inventory) | `0b87310b1717f753ab2b39e940ee03efbb1cbbaa76d52b58ec42d9ce741dec76` |

**Confirmed:** A's Juggernaut already exactly matches B and also matches the public Hugging Face file SHA-256. Keep A's existing file: do not re-download it. GitHub source is byte-identical to the source stored in B's model Volume. Planningo's public `add-detail-xl.safetensors` SHA-256 equals B's Detail Tweaker XL LoRA; the original filename may differ when installed at `loras/Detail_Tweaker_XL.safetensors`.

**Critical model registry evidence:** B's `models.json`, sanitized to non-secret metadata, reports exactly:
- active checkpoint `RealVisXL V5.0 Lightning` at `/models/checkpoints/staging/RealVisXL_V5_0_Lightning.safetensors`
- active LoRA `Detail Tweaker XL` at `/models/loras/Detail_Tweaker_XL.safetensors`

The Lightning checkpoint is not among the three built-in entries; **its path was not inventoried in the earlier run**, so its existence, size and checksum remain UNVERIFIED. Do NOT silently omit it from the clone. Investigate B's `/checkpoints/staging` read-only, and confirm exact variant before downloading on A. `SG161222/RealVisXL_V5.0_Lightning` has a public `RealVisXL_V5.0_Lightning_fp16.safetensors` with SHA-256 `fabcadd9330dcc4f9702063428d40b9d4d07168d8acefc819b8d1d9db466b3ec`, but this is not proven identical to B's active registered checkpoint.

Public upstream exact candidate hashes (independent of B full-file hashes):
- RealVisXL V5.0 FP16: `6a35a7855770ae9820a3c931d4964c3817b6d9e3c6f9c4dabb5b3a94e5643b80` from `SG161222/RealVisXL_V5.0`;
- CyberRealistic XL V10 FP16: `fd5e870b5bbce4bddeb64f4bb8e49c57f84ab793c0262a503f0123be435e667d` from `cyberdelia/CyberRealisticXL`;
- Detail Tweaker XL: `0d9bd1b873a7863e128b4672e3e245838858f71469a3cec58123c16c06f83bd7` from `Planningo/detail-tweaker-XL`.

Use pinned URLs, published digests and safe atomic install-to-A workflow. Verify all B variants that matter before claiming exact parity. The optional `full_b_model_hashes` input was **false** in run 37829108537; do not represent the B RealVisXL/CyberRealistic full-file hashes as measured.

No Modal account mutation was performed by the manifest workflow.

## 2026-10-09 Modal A model installation outcome — SUCCESS (verified run)

- Evidence: [GitHub Actions run 37838559501](https://github.com/iqbalhimel004/Image-generator-development/actions/runs/37838559501), job `113521811355`, event `workflow_dispatch`; `status=completed`, `conclusion=success`, source main `464c7e507dc14b7b664f71e4534d6d7cd6ed9e6e`.
- Profile/Volume pre-write owner gate `MODAL_A_IDENTITY_PASS`; original Juggernaut `A_JUGGERNAUT_VERIFIED_AND_RETAINED`, no re-download.
- Exact `A_MODEL_VERIFIED_AND_COMMITTED` for **all four** new artifacts: `checkpoints/RealVisXL_V5.0_fp16.safetensors`, `checkpoints/CyberRealisticXLPlay_V10.0_FP16.safetensors`, `checkpoints/staging/RealVisXL_V5_0_Lightning.safetensors`, and `loras/Detail_Tweaker_XL.safetensors`.
- `MODAL_A_MODEL_INSTALL_COMPLETE=YES`; run elapsed ~10 minutes 20 seconds; SHA-256 validation and explicit A Volume commit for each model are enforced by the verified installer source. The runner did not use B tokens, and did not execute B writes or app deployment.
- The earlier attempt, [run 37837529551](https://github.com/iqbalhimel004/Image-generator-development/actions/runs/37837529551), failed before import due a literal `\\n` inside a Python `except` statement. PR #23 fixed the syntax and added no-Modal PR CI; [CI run 37838064940](https://github.com/iqbalhimel004/Image-generator-development/actions/runs/37838064940) passed before this successful install.
- **Not yet completed:** A `aperture-config` Volume; A independent `auth.json` and session key; A `models.json` entries for Lightning and LoRA; A `gemini-api-key` Secret; A fixed fp16 VAE directory; A functional deployment and end-to-end generation tests. A's existing ADetailer face/hand models were previously inventoried, but entire 7-file B directory parity remains unverified.
- **Deployment security hold:** The existing web source uses `modal.Secret.from_name("gemini-api-key")` for both translator and web, and `config_volume = modal.Volume.from_name("aperture-config", create_if_missing=True)`. Its auth code falls back to a source-defined built-in password if `/config/auth.json` is missing/unreadable. **Do not deploy A or publish its URL before an independently provisioned hashed login record is verified.** Avoid sharing plaintext passwords or API keys in GitHub logs, workflow inputs, repository files, or chat.
- Production Cloudflare hostname `image.iqbalsir.tech` continues to belong to B; never repoint or redeploy B as part of A setup.
