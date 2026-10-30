"""Run the website on this PC: http://127.0.0.1:8000

On Vercel the CDN serves public/; locally this mounts it next to the API.
Usage:  python scripts/dev_server.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import uvicorn  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from stock_analyzer.web.api import app  # noqa: E402

app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "..", "public"), html=True))

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8000")))
