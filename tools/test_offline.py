"""Run the test suite without live model calls or access to user projects."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["EMBEDDER_BACKEND"] = "hashing"
os.environ["OPENAI_API_KEY"] = ""
os.environ["OPENROUTER_API_KEY"] = ""

async def offline_send(*args, **kwargs):
    raise RuntimeError("Live HTTP disabled in offline tests")

with tempfile.TemporaryDirectory(prefix="makal-tests-") as temporary:
    os.environ["PROJECTS_ROOT"] = temporary
    import httpx
    with patch.object(httpx.AsyncClient, "send", offline_send):
        suite = unittest.defaultTestLoader.discover("tests", top_level_dir=".")
        result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(not result.wasSuccessful())
