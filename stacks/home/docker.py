"""The NAS's Docker, through the narrow proxy of the homepage stack: read lists, restart one container.

What it lets through is decided in stacks/homepage/docker-proxy.cfg. DOCKER_URL is the path of its
socket file, or an http:// address in tests.
"""
import http.client
import json
import os
import re
import socket
import urllib.parse

WHERE = os.environ.get("DOCKER_URL", "/run/docker-proxy/docker.sock")
_NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
STOP_S = 20          # how long a container may take to close by itself before Docker kills it


class _Unix(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def request(method, path, timeout=10):
    """The answer's body. OSError if Docker can't be reached or refuses."""
    if WHERE.startswith("/"):
        conn = _Unix(WHERE, timeout)
    else:
        conn = http.client.HTTPConnection(urllib.parse.urlsplit(WHERE).netloc, timeout=timeout)
    try:
        conn.request(method, path)
        r = conn.getresponse()
        body = r.read()
        if r.status >= 300:
            raise OSError(f"Docker answered {r.status}")
        return body
    except http.client.HTTPException as e:
        raise OSError(f"Docker: {type(e).__name__}") from None
    finally:
        conn.close()


def containers():
    return json.loads(request("GET", "/containers/json?all=1"))


def container(cid):
    return json.loads(request("GET", f"/containers/{cid}/json"))


def image(image_id):
    return json.loads(request("GET", f"/images/{image_id}/json"))


def restart(name):
    if not _NAME.match(name):
        raise ValueError("container name")
    request("POST", f"/containers/{name}/restart?t={STOP_S}", timeout=STOP_S + 40)
