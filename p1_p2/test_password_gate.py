"""password_gate lets a request through only with the shared password. Run: <project-python> test_password_gate.py"""
import base64

from p1p2 import password_gate


class Request:
    def __init__(self, authorization=None):
        self.headers, self.sent = ({"Authorization": authorization} if authorization else {}), None

    def send(self, code, body, ctype="application/json", extra=()):
        self.sent = code, dict(extra)


def basic(text):
    return "Basic " + base64.b64encode(text.encode()).decode()


route = password_gate(lambda self, method: "routed " + method, "correct horse battery")
for header in (None, "Bearer x", "Basic", "Basic !!!not-base64", basic("anyone:wrong"), basic("correct horse battery"),   # the last has no "user:" part
               basic("anyone:correct horse batter"), basic("anyone:correct horse battery ")):
    r = Request(header)
    assert route(r, "GET") is None and r.sent[0] == 401 and "Basic" in r.sent[1]["WWW-Authenticate"], header
for user in ("", "nam", "giám khảo"):
    r = Request(basic(user + ":correct horse battery"))
    assert route(r, "POST") == "routed POST" and r.sent is None, user
print("test_password_gate: ok")
