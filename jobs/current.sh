# JOB 37: read-only — modal billing for both workspaces (no changes anywhere).
set -u
for p in account-b account-a; do echo "########## $p ##########"; MODAL_PROFILE=$p modal billing --help 2>&1 | head -20; MODAL_PROFILE=$p modal billing 2>&1 | head -40; for sub in balance usage credits summary; do MODAL_PROFILE=$p modal billing $sub 2>&1 | head -30; done; done
