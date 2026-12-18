"""One-time: mint a long-lived Google refresh token for the SENDER account (run on any computer, once).

Prereqs (docs/SETUP.md): Google Cloud project, Gmail/Drive/YouTube Data/YouTube Analytics APIs enabled,
OAuth consent screen = External + **In production** (Testing status issues refresh tokens that expire in 7 days),
OAuth client of type "Desktop app". Sign in with the account that owns the YouTube channel and sends the emails.

usage: python scripts/google_auth.py CLIENT_ID CLIENT_SECRET
Prints the refresh token once; paste it into the GitHub secret GOOGLE_REFRESH_TOKEN. Never commit it.
"""
import http.server, secrets, sys, threading, urllib.parse, webbrowser
import requests
sys.path.insert(0, ".")
from stickman.ops.google import SCOPES

cid, csec = sys.argv[1], sys.argv[2]
state = secrets.token_urlsafe(16)
port = 8765
redirect = f"http://127.0.0.1:{port}/"
got = {}

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        got.update({k: v[0] for k, v in q.items()})
        self.send_response(200); self.end_headers(); self.wfile.write(b"Done. You can close this tab.")
    def log_message(self, *a): pass

srv = http.server.HTTPServer(("127.0.0.1", port), H)
threading.Thread(target=srv.handle_request, daemon=True).start()
url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(dict(
    client_id=cid, redirect_uri=redirect, response_type="code", scope=" ".join(SCOPES),
    access_type="offline", prompt="consent", state=state, include_granted_scopes="true"))
print("Opening:", url); webbrowser.open(url)
while "code" not in got and "error" not in got: pass
assert got.get("state") == state, "state mismatch"
r = requests.post("https://oauth2.googleapis.com/token", data=dict(code=got["code"], client_id=cid, client_secret=csec,
                  redirect_uri=redirect, grant_type="authorization_code"), timeout=30)
r.raise_for_status(); j = r.json()
print("\nGOOGLE_REFRESH_TOKEN =", j["refresh_token"])
print("granted scopes:", j.get("scope"))
