"""python -m nauta_sync: settings from the environment
(docs/connect.md#running-the-service)."""
import asyncio
import logging
import os

from nauta_sync.service import Service


async def main():
    service = Service(os.environ.get("NAUTA_SYNC_NAVIDROME", "http://navidrome:4533"),
                      os.environ.get("NAUTA_SYNC_HOST", "0.0.0.0"),
                      int(os.environ.get("NAUTA_SYNC_PORT", "8080")))
    await service.start()
    await asyncio.Event().wait()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    asyncio.run(main())
