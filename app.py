"""Entry point: start the tournament manager and open it in the browser.

Usage:
    python app.py            # starts on http://127.0.0.1:8625
    python app.py --port 0   # pick any free port
"""

from __future__ import annotations

import argparse
import threading
import webbrowser

from tournament.server import make_server

DEFAULT_PORT = 8625


def main() -> None:
    parser = argparse.ArgumentParser(description="Little-Chess: offline Swiss chess tournament manager")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help=f"port to listen on (default {DEFAULT_PORT}, 0 = any free port)")
    parser.add_argument("--no-browser", action="store_true",
                        help="do not open the browser automatically")
    args = parser.parse_args()

    try:
        server = make_server(port=args.port)
    except OSError:
        # Port taken (e.g. a second copy is running) — fall back to any free one.
        server = make_server(port=0)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Little-Chess running at {url}")
    print("Press Ctrl+C to stop. All data is saved in tournament.db.")

    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped. Your tournament data is saved.")


if __name__ == "__main__":
    main()
