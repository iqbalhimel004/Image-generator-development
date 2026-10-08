# Modal A isolated configuration bootstrap — safety review (2026-10-09)

## Status
**PREPARATION ONLY; NOT EXECUTABLE / NOT DEPLOYABLE AS A COMPLETE AUTH SOLUTION.** This branch is intentionally kept as a draft PR and must not be merged or run without a follow-up validated A-only app adaptation and explicit user approval.

Existing Modal A model installation success is evidenced by GitHub Actions run 37838559501.

## Critical integration gap
The current shared `app/juggernaut_app.py`:
- uses `config_volume = modal.Volume.from_name("aperture-config", create_if_missing=True)`;
- reads `/config/auth.json` for a web-login password hash but **falls back to source-defined `UI_PASSWORD`** if auth config is unavailable/invalid;
- verifies admin privilege against **source-defined `ADMIN_SECRET_HASH`**, NOT against an `admin.json` file;
- requires `modal.Secret.from_name("gemini-api-key")` in translator and web code;
- reads `/config/models.json` to expose Lightning checkpoint and Detail Tweaker LoRA.

Thus, do not claim independent admin authentication merely because `admin.json` is present. A-only app adaptation is required, retaining B's app source unchanged on B.

## Planned implementation (not yet authorized to execute)
1. Create an **A-only** adapted application under `migration/`; do **not** modify `app/**`, `jobs/**` or existing deployment workflow, avoiding any B auto-deploy trigger.
2. A-only app must **fail closed** if auth config is missing/malformed (no source password fallback); it must load its admin hash from a separate account-local configuration, never log either secret, and must use its own Modal URL, not `image.iqbalsir.tech`.
3. A-only setup must be gated by explicit identity and user confirmation, with credentials provisioned out-of-band into secured GitHub Actions secrets (never workflow_dispatch inputs, file source, log or chat).
4. Confirm supported Modal SDK methods for transferring credentials to a remote bootstrap function, and verify preflight compile/import behavior before merging.
5. Include exact model paths in `models.json`; persist session key; initialize from scratch only; provide a documented recovery plan for interrupted first initialization.
6. Independently arrange `gemini-api-key` Secret in **Modal A**; the B Secret is not copied or read. Check VAE and ADetailer parity separately.
7. **No deployment** until successful authentication checks and independent user approval.

## Current authorized boundaries
- GitHub preparatory draft PR allowed.
- Modal A configuration writes, Secret creation, bootstrap execution and web deployment **not yet authorized**.
- Modal B strictly **read-only and unchanged**.
