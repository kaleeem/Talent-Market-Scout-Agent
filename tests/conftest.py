import os
import sys

# Ensure project root is on sys.path for both `pytest` and `python -m pytest`
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

# Set dummy keys before any src module is imported so tests run offline with no .env
os.environ.setdefault("GOOGLE_API_KEY", "test-google-key")
os.environ.setdefault("ADZUNA_APP_ID", "test-adzuna-id")
os.environ.setdefault("ADZUNA_APP_KEY", "test-adzuna-key")
