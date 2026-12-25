"""Settings shared by every test."""

import os

# TestClient sends Host: testserver; the app answers only loopback host names unless told otherwise.
os.environ.setdefault("CONSTELLATION_ALLOWED_HOSTS", "*")
