"""Container entry point. Bind to loopback when running directly."""
import os
from waitress import serve
from service import DB, application, initialize

if __name__ == "__main__":
    initialize(DB)
    serve(application, host=os.getenv("BIND", "127.0.0.1"), port=8765, threads=4,
          max_request_body_size=1024, expose_tracebacks=False)
