"""One-time: exchange a short-lived Facebook user token for a long-lived one, then fetch the Page token.

A Page token obtained from a long-lived user token reports expires_at=0 (no expiry) in debug_token; it can still be
invalidated by a password change, removing the app, or losing the Page role. The most durable option is a
Business Manager *system user* token with the Page assigned (see docs/SETUP.md). Both are verified by `cli health`.

usage: python scripts/meta_page_token.py APP_ID APP_SECRET SHORT_USER_TOKEN PAGE_ID
"""
import sys, requests
app, sec, short, page = sys.argv[1:5]
G = "https://graph.facebook.com/v25.0"
lt = requests.get(f"{G}/oauth/access_token", params=dict(grant_type="fb_exchange_token", client_id=app, client_secret=sec,
                  fb_exchange_token=short), timeout=30).json()["access_token"]
pages = requests.get(f"{G}/me/accounts", params={"access_token": lt, "fields": "id,name,access_token,tasks"}, timeout=30).json()["data"]
p = next(x for x in pages if x["id"] == page)
dbg = requests.get(f"{G}/debug_token", params={"input_token": p["access_token"], "access_token": f"{app}|{sec}"}, timeout=30).json()["data"]
print("Page:", p["name"], "tasks:", p.get("tasks"))
print("expires_at:", dbg.get("expires_at"), "(0 = never)  data_access_expires_at:", dbg.get("data_access_expires_at"))
print("scopes:", dbg.get("scopes"))
print("\nFB_PAGE_TOKEN =", p["access_token"])
