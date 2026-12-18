"""PART: local start.  python run.py  ->  http://127.0.0.1:5000"""
import logging
import os
from pathlib import Path

# read settings from a .env file, if there is one
env = Path(__file__).with_name(".env")
if env.exists():
    for line in env.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and not key.startswith("#") and value.strip():
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))

from web import create_app  # noqa: E402  (settings must be loaded first)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    port = int(os.environ.get("PORT", "5000"))
    print(f"\n  Issue Triage is running: open http://127.0.0.1:{port}\n")
    create_app().run(host="127.0.0.1", port=port, threaded=True)
