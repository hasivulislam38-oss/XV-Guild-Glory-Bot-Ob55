import asyncio
import os
import sys

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "src"), os.path.join(ROOT_DIR, "src", "proto")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from src.server import create_web_app, main

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
