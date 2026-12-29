"""Run with: uvicorn app.main:app"""
import logging

from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

from .server import create_app  # noqa: E402

app = create_app()
