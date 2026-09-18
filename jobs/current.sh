# JOB 46: [B] OFFLINE UI BUILD TEST ONLY (no deploy) — Aperture Studio layout vs previous UI. A untouched.
set -u
export MODAL_PROFILE=account-b
python3 -m pip install --quiet "gradio==5.49.1" fastapi pillow 2>&1 | tail -2
python3 -c "import gradio,sys; print('gradio', gradio.__version__, 'python', sys.version.split()[0])"
python3 -m py_compile app/juggernaut_app.py && echo "syntax OK"
python3 tools/ui_build_test.py app/juggernaut_app.py app/baseline_prev.py 2>&1 | tail -40
echo "test exit=${PIPESTATUS[0]}"
echo done
