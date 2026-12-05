"""Send one discussion turn to a local llama-server."""

import http.client
import json
import os
import sys
from urllib.parse import urlsplit


URL_ENV = "AGENTS_BAR_LLAMA_CPP_URL"
DEFAULT_URL = "http://127.0.0.1:8080"


def main():
    try:
        url = urlsplit(os.environ.get(URL_ENV) or DEFAULT_URL)
        port = url.port
    except ValueError:
        return f"Set {URL_ENV} to a valid loopback HTTP URL."
    if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or url.username is not None or url.query or url.fragment
            or url.path.rstrip("/") not in {"", "/v1"}):
        return f"Set {URL_ENV} to a loopback HTTP URL, such as {DEFAULT_URL}."

    body = json.dumps({
        "model": os.environ.get("AGENTS_BAR_LLAMA_CPP_MODEL") or "llama.cpp",
        "messages": [{"role": "user", "content": sys.stdin.buffer.read().decode("utf-8")}],
        "stream": False,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if key := os.environ.get("AGENTS_BAR_LLAMA_CPP_API_KEY"):
        headers["Authorization"] = f"Bearer {key}"

    connection = http.client.HTTPConnection(url.hostname, port)
    try:
        connection.request("POST", "/v1/chat/completions", body, headers)
        response = connection.getresponse()
        if response.status != 200:
            return f"llama-server returned HTTP {response.status}."
        sys.stdout.buffer.write(response.read())
    except (OSError, ValueError, http.client.HTTPException):
        return "Could not complete the request to llama-server. Check that the local server is running."
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
