"""PART: production entry point, used by gunicorn (see Dockerfile)."""
from web import create_app

app = create_app()
