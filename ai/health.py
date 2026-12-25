import http.client
import json
import re
import socket
import sys


def check(path):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        client.connect(path)
        client.sendall(b"GET /healthz HTTP/1.0\r\n\r\n")
        with http.client.HTTPResponse(client) as response:
            response.begin()
            version = json.loads(response.read(1024)).get("version", "")
            if response.status != 200 or not re.fullmatch("[0-9a-f]{64}", version):
                raise ValueError("model not ready")


if __name__ == "__main__":
    check(sys.argv[1])
