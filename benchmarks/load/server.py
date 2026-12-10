"""Serve Provena for load tests with the hash embedder (see embedder.py).

    PROVENA_DATABASE_URL=... uvicorn --app-dir benchmarks/load server:app --workers 4
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from embedder import HashEmbedder
from provena.api import Settings, create_app

app = create_app(Settings(database_url=os.environ["PROVENA_DATABASE_URL"], bootstrap_token="", memory_provider="none"), intelligence=HashEmbedder())
