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

## Draft implementation added after initial review
- `migration/build_modal_a_app.py` generates an **isolated A-only source** from the exact pinned B-version source. It fails if the production source SHA changes or any expected patch anchor is missing. A uses a different Modal app name and does not expose B's Cloudflare hostname.
- A login now fails closed if auth config is missing/unreadable, and the admin-secret verification reads `/config/admin.json`; the original in `app/` is never modified. This generator must pass syntax/build tests before deployment.
- `.github/workflows/modal-a-config-static.yml` compiles the scripts, generates isolated source, and checks patch invariants without any Modal credentials. Its **CI run must be observed SUCCESS** before approval for merge.
- `.github/workflows/modal-a-config-bootstrap.yml` is explicitly manual, requires typed approval, checks A's Volume owner and absence of prior A config before creating a Volume, and expects independent GitHub Actions Secrets `MODAL_A_WEB_PASSWORD` and `MODAL_A_ADMIN_SECRET`. Neither password may go into workflow inputs or logs. Its existence in the Draft PR **does not authorize its execution**.
- Bootstrap credentials are consumed from GitHub Actions environment by `modal.Secret.from_local_environ`; verify compatible Modal SDK semantics in runtime before approving execution. There is intentionally no automatic deployment in the bootstrap workflow.
- A application still needs an A-only deployment workflow, A `gemini-api-key` Secret, and VAE setup. Do not expose the A app URL until auth checks pass.

## 2026-10-09 readiness and operator provisioning
- A bootstrap now writes `/config/bootstrap.ready` with exact bytes `modal-a-ready-v1\\n` **after** verifying all four configuration files and just before the Volume commit. The A-only app checks the marker on EVERY login and refuses authentication when the marker is absent or invalid. Interrupted initialization may leave partial files but must never become usable without a valid marker.
- Bootstrap is intentionally **fresh-only**: if the first write fails and partial files remain, the next attempt refuses overwrite. The administrator must inspect the A Volume and decide a separate, audited recovery action. Do not delete or auto-recreate an unknown existing config Volume as an automated retry; do not touch B.
- Scoped GitHub Actions secrets: the workflow expects repository secrets `MODAL_A_WEB_PASSWORD` (independent web password, minimum 16 printable ASCII characters, maximum 128, not containing colon) and `MODAL_A_ADMIN_SECRET` (different independent admin secret, minimum 20 printable ASCII characters, maximum 128). Set them in GitHub repository Settings > Secrets and variables > Actions > Repository secrets. **Never send actual values via chat, PRs, workflow inputs, or logs.** Do not copy the existing B credentials.
- The existing Modal A credentials `MODAL_A_TOKEN_ID` and `MODAL_A_TOKEN_SECRET` remain separate. Only the bootstrap action's **initialization step** receives plaintext A password/secret environment values; build/static validation steps receive neither.
- This PR stays Draft and must not be merged until latest expanded CI finishes successfully, PR files and workflow are rechecked, and the user explicitly approves merging. **Do not trigger the bootstrap** until repository secrets are provisioned and independent A-write permission is obtained.
- The A `gemini-api-key` Modal Secret and optional fp16-fixed VAE have NOT been provisioned. A web deployment remains blocked.

## 2026-10-09 offline bootstrap regression tests
- Draft PR #24 includes `migration/test_modal_a_bootstrap_offline.py`, importing the REAL initialization body under a mock Modal module and synthetic, non-production secrets.
- [Run 37843923529](https://github.com/iqbalhimel004/Image-generator-development/actions/runs/37843923529) was **SUCCESS**: Python compilation, offline bootstrap tests, A-only source generation, and secret-scoping static checks passed.
- Tests cover successful fresh initialization, separate salted web/admin hashes, absence of plaintext passwords in config files, `0600` permissions, exact readiness marker, model registry, re-initialization rejection without changes, partial config refusal, malformed hash rejection and invalid credential rejection.
- The test does not authenticate with Modal or perform a real network/Volume commit. No claim of live runtime validation or delivery of the deployed A application is made.
- Next human prerequisite: create secure GitHub repository secrets `MODAL_A_WEB_PASSWORD` and `MODAL_A_ADMIN_SECRET` *out-of-band*, not in chat or workflow input. Do not create a Modal A config Volume, deploy, or merge this Draft until separately authorized.

## 2026-10-10 bootstrap failed run and recovery fix (pending)
- Workflow dispatch [run 37974889503](https://github.com/iqbalhimel004/Image-generator-development/actions/runs/37974889503) verified: A identity gate succeeded; remote function failed on `RuntimeError: Config mount is symlinked` before any config file writes. Modal can expose a Volume mount as a symlink; rejecting the mount itself was overrestrictive.
- This PR accepts a real, accessible Volume directory even if its mount path is a symlink. It refuses to write if **any** file/entry already exists in the root. No deletion, cleanup or overwrite is performed.
- The workflow permits an already-created `aperture-config` Volume only when its `created_by` is verified as `iqbalhimel004`. Remote initializer independently refuses any nonempty root. A failure after partial writes requires separate investigation and authorization.
- The A-only app still requires a verified `bootstrap.ready` marker and fails closed if absent. No B changes or deployment.
- Do not rerun the bootstrap until this fix has passed CI, has been merged with separate approval, and the operator again authorizes an A-only run.
