"""A small local web app to try walkthroughs on, with nothing real behind it: ``clapper-walkthrough demo-app``.

It has what real apps make hard: a login form (demo@example.com / demo-password), then a one-time code screen
(the code is in the demo mailbox), or a sign-in link sent "by email" (also in the mailbox), a page that loads
its data late, and buttons that would change something real (Send invite, Delete project). Everything lives in
memory and is gone when it stops. It listens on 127.0.0.1 only.
"""

from __future__ import annotations

import html
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Final
from urllib.parse import parse_qs, urlsplit

EMAIL: Final = "demo@example.com"
PASSWORD: Final = "demo-password"  # noqa: S105 - the demo's own made-up login
CODE: Final = "246810"

STYLE = """
body{font:16px/1.5 -apple-system,system-ui,sans-serif;margin:0;background:#f6f7f9;color:#1d2330}
header{display:flex;gap:24px;align-items:center;padding:14px 28px;background:#fff;border-bottom:1px solid #e3e6ea}
header b{margin-right:24px} header a{color:#344;text-decoration:none} main{padding:32px 28px;max-width:860px}
.card{background:#fff;border:1px solid #e3e6ea;border-radius:6px;padding:24px;margin-bottom:20px}
input{font:inherit;padding:9px 12px;border:1px solid #c8ced6;border-radius:5px;width:320px;display:block;margin:6px 0 14px}
button{font:inherit;padding:9px 16px;border:0;border-radius:5px;background:#2f5bea;color:#fff;cursor:pointer}
button.danger{background:#c9372c} table{border-collapse:collapse;width:100%} td{padding:8px 0;border-bottom:1px solid #eef0f3}
.muted{color:#6b7380}
"""


class State:
    def __init__(self) -> None:
        self.sessions: dict[str, str] = {}  # cookie -> "half" (password ok) | "in"
        self.links: dict[str, str] = {}  # one-time sign-in link tokens
        self.mailbox: list[str] = []
        self.members = ["Alex Doe", "Sam Lee"]
        self.invited: list[str] = []
        self.projects = ["Website relaunch", "Mobile app"]


def page(title: str, body: str, nav: bool = False) -> bytes:
    bar = ""
    if nav:
        bar = (
            "<header><b>Acme Projects</b><a href='/app'>Dashboard</a><a href='/app/members'>Members</a>"
            "<a href='/app/projects'>Projects</a><a href='/logout'>Log out</a></header>"
        )
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)} - Acme Projects</title>"
        f"<style>{STYLE}</style></head><body>{bar}<main>{body}</main></body></html>"
    ).encode()


def make_handler(st: State) -> type[BaseHTTPRequestHandler]:
    class H(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return None

        def _sid(self) -> str:
            for part in (self.headers.get("cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == "acme":
                    return v
            return ""

        def _who(self) -> str:
            return st.sessions.get(self._sid(), "")

        def _send(self, body: bytes, status: int = 200, cookie: str = "") -> None:
            self.send_response(status)
            self.send_header("content-type", "text/html; charset=utf-8")
            if cookie:
                self.send_header("set-cookie", f"acme={cookie}; Path=/; HttpOnly; SameSite=Lax")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _go(self, to: str, cookie: str = "") -> None:
            self.send_response(303)
            self.send_header("location", to)
            if cookie:
                self.send_header("set-cookie", f"acme={cookie}; Path=/; HttpOnly; SameSite=Lax")
            self.send_header("content-length", "0")
            self.end_headers()

        def _form(self) -> dict[str, str]:
            n = int(self.headers.get("content-length") or 0)
            got = parse_qs(self.rfile.read(n).decode())
            return {k: v[0] for k, v in got.items()}

        def do_GET(self) -> None:  # noqa: N802
            u = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path == "/":
                return self._go("/app" if self._who() == "in" else "/login")
            if u.path == "/login":
                return self._send(page("Log in", LOGIN))
            if u.path == "/verify":
                if self._who() != "half":
                    return self._go("/login")
                return self._send(page("Check your code", VERIFY))
            if u.path == "/check-email":
                return self._send(page("Check your email", "<div class='card'><h1>Check your email</h1>"
                                       "<p>We sent you a sign-in link. Open it, or paste it where you were "
                                       "asked.</p></div>"))  # fmt: skip
            if u.path == "/magic":
                if q.get("token") in st.links:
                    st.links.pop(q["token"])
                    sid = secrets.token_hex(16)
                    st.sessions[sid] = "in"
                    return self._go("/app", sid)
                return self._send(page("Link expired", "<p>That link has expired.</p>"), 400)
            if u.path == "/mailbox":  # the demo's email inbox (a real app would send these)
                rows = "".join(f"<li>{html.escape(m)}</li>" for m in st.mailbox) or "<li>Empty.</li>"
                return self._send(page("Mailbox", f"<h1>Demo mailbox</h1><ul>{rows}</ul>"))
            if u.path == "/logout":
                st.sessions.pop(self._sid(), None)
                return self._go("/login")
            if not u.path.startswith("/app"):
                return self._send(page("Not found", "<p>Not found.</p>"), 404)
            if self._who() != "in":
                return self._go("/login")
            if u.path == "/app":
                return self._send(page("Dashboard", DASHBOARD, nav=True))
            if u.path == "/app/members":
                rows = "".join(f"<tr><td>{html.escape(m)}</td><td class='muted'>Member</td></tr>"
                               for m in st.members)  # fmt: skip
                rows += "".join(f"<tr><td>{html.escape(m)}</td><td class='muted'>Invited</td></tr>"
                                for m in st.invited)  # fmt: skip
                return self._send(page("Members", MEMBERS.replace("{rows}", rows), nav=True))
            if u.path == "/app/projects":
                rows = "".join(
                    f"<tr><td>{html.escape(p)}</td><td><form method='post' action='/app/projects/delete'>"
                    f"<input type='hidden' name='name' value='{html.escape(p)}'>"
                    "<button class='danger'>Delete project</button></form></td></tr>"
                    for p in st.projects
                )
                return self._send(page("Projects", f"<h1>Projects</h1><div class='card'><table>{rows}</table>"
                                       "</div>", nav=True))  # fmt: skip
            if u.path == "/app/reports":
                return self._send(page("Reports", REPORTS, nav=True))
            return self._send(page("Not found", "<p>Not found.</p>"), 404)

        def do_POST(self) -> None:  # noqa: N802
            u = urlsplit(self.path)
            f = self._form()
            if u.path == "/login":
                if f.get("email") == EMAIL and f.get("password") == PASSWORD:
                    sid = secrets.token_hex(16)
                    st.sessions[sid] = "half"
                    st.mailbox.append(f"Your Acme sign-in code is {CODE}")
                    return self._go("/verify", sid)
                return self._send(page("Log in", LOGIN.replace("<!--err-->", "<p class='danger'>Wrong email "
                                       "or password.</p>")), 401)  # fmt: skip
            if u.path == "/login-link":
                token = secrets.token_urlsafe(12)
                st.links[token] = f.get("email", "")
                host = self.headers.get("host") or "127.0.0.1"
                st.mailbox.append(f"Sign in to Acme: http://{host}/magic?token={token}")
                return self._go("/check-email")
            if u.path == "/verify":
                if self._who() == "half" and f.get("code") == CODE:
                    st.sessions[self._sid()] = "in"
                    return self._go("/app")
                return self._send(page("Check your code", VERIFY), 401)
            if self._who() != "in":
                return self._go("/login")
            if u.path == "/app/invite":
                if f.get("email"):
                    st.invited.append(f["email"])
                return self._go("/app/members")
            if u.path == "/app/projects/delete":
                if f.get("name") in st.projects:
                    st.projects.remove(f["name"])
                return self._go("/app/projects")
            return self._send(page("Not found", "<p>Not found.</p>"), 404)

    return H


LOGIN = """<div class='card'><h1>Log in to Acme</h1><!--err-->
<form method='post' action='/login'>
<label>Email<input type='email' name='email' autocomplete='username'></label>
<label>Password<input type='password' name='password' autocomplete='current-password'></label>
<button>Log in</button></form>
<p class='muted'>Or get a sign-in link by email:</p>
<form method='post' action='/login-link'><input type='email' name='email' placeholder='you@example.com'>
<button>Email me a link</button></form></div>"""
VERIFY = """<div class='card'><h1>Enter your code</h1><p>We sent a 6-digit code to your email.</p>
<form method='post' action='/verify'><input name='code' autocomplete='one-time-code' inputmode='numeric'
maxlength='6'><button>Verify</button></form></div>"""
DASHBOARD = """<h1>Dashboard</h1><div class='card'><p>Welcome back. 2 projects, 2 members.</p>
<p><a href='/app/reports'>Open reports</a></p></div>"""
MEMBERS = """<h1>Members</h1><div class='card'><table>{rows}</table></div>
<div class='card'><h2>Invite a teammate</h2><form method='post' action='/app/invite'>
<label>Their email<input type='email' name='email'></label><button>Send invite</button></form></div>"""
REPORTS = """<h1>Reports</h1><div class='card' id='r'><p class='muted'>Loading…</p></div>
<script>setTimeout(()=>{document.getElementById('r').innerHTML='<h2>Projects on time</h2><p>92%</p>'},2500)</script>"""


def serve(port: int = 4320) -> tuple[ThreadingHTTPServer, State]:
    """Start the demo app on 127.0.0.1 in a background thread. Returns the server and its state."""
    st = State()
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, st
