"""Start the local FastAPI workspace and open it only after successful startup."""
import argparse
import threading
import time
import webbrowser
import uvicorn
from tdm.workspace import app


def main():
    parser = argparse.ArgumentParser(description='TDM local workspace')
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=args.port))
    done = threading.Event()
    if not args.no_browser:
        def open_when_ready():
            while not done.is_set():
                if server.started:
                    webbrowser.open(f'http://127.0.0.1:{args.port}/')
                    return
                time.sleep(0.1)
        threading.Thread(target=open_when_ready, daemon=True).start()
    try:
        server.run()
    finally:
        done.set()


if __name__ == '__main__':
    main()
