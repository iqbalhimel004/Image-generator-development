# Image generator development

Runner repo for migrating the Juggernaut image generator between Modal accounts.

- `.github/workflows/modal.yml` runs `jobs/current.sh` on every push to `jobs/**` or `app/**` and commits output to `results/latest.log`.
- `tools/setup_profiles.py` builds `~/.modal.toml` from the 4 repository secrets.
- `app/` will hold the deployed Modal app source.
