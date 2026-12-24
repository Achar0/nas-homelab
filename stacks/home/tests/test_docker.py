import json
import os
import socket
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import docker  # noqa: E402


class OverTheSocket(unittest.TestCase):
    """docker.py against a tiny server on a Unix socket, like the proxy's."""

    def serve(self, *answers):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path, asked = os.path.join(d.name, "docker.sock"), []
        srv = socket.socket(socket.AF_UNIX)
        self.addCleanup(srv.close)
        srv.bind(path)
        srv.listen(2)

        def run():
            for status, body in answers:
                conn, _ = srv.accept()
                asked.append(conn.recv(4096).split(b"\r\n")[0].decode())
                conn.sendall(f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
                conn.close()
        t = threading.Thread(target=run, daemon=True)
        t.start()
        self.addCleanup(t.join, 3)
        self.addCleanup(setattr, docker, "WHERE", docker.WHERE)
        docker.WHERE = path
        return asked

    def test_lists_and_restarts(self):
        asked = self.serve(("200 OK", json.dumps([{"Id": "a"}]).encode()), ("204 No Content", b""))
        self.assertEqual(docker.containers(), [{"Id": "a"}])
        docker.restart("adguardhome-8080")
        self.assertEqual(asked, ["GET /containers/json?all=1 HTTP/1.1", "POST /containers/adguardhome-8080/restart?t=20 HTTP/1.1"])

    def test_a_refusal_is_an_oserror(self):
        self.serve(("403 Forbidden", b"no"))
        with self.assertRaises(OSError):
            docker.containers()

    def test_nobody_there(self):
        self.addCleanup(setattr, docker, "WHERE", docker.WHERE)
        docker.WHERE = "/nowhere/docker.sock"
        with self.assertRaises(OSError):
            docker.containers()

    def test_only_a_container_name_can_be_restarted(self):
        for bad in ("", "../create", "a/b", "a?x=1", "-a", "a b"):
            with self.assertRaises(ValueError):
                docker.restart(bad)


if __name__ == "__main__":
    unittest.main()
