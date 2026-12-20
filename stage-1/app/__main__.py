"""Start the service: python -m app"""

import os
import signal

from app.server import Server
from app.service import Service
from app.store import Store


def main():
    # Every answered request is already on disk, so stopping at once is safe.
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    store = Store(os.environ.get("DATA_DIR", "data"))
    address = ("0.0.0.0", int(os.environ.get("PORT", "8080")))
    Server(address, Service(store)).serve_forever()


if __name__ == "__main__":
    main()
