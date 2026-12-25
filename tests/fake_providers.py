"""A stand-in for Google, Facebook and X. Like the real ones, it refuses a wrong secret, callback
address or PKCE verifier. What it will say about a person travels inside the code."""

import base64
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import httpx

KEYS = {
    f"{provider}_client_{part}": f"{provider}-{part}"
    for provider in ("google", "facebook", "x")
    for part in ("id", "secret")
}
HOSTS = {
    "oauth2.googleapis.com": "google",
    "openidconnect.googleapis.com": "google",
    "graph.facebook.com": "facebook",
    "api.x.com": "x",
}


def _pack(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode()


def agree(login_url: str, me: dict) -> dict[str, str]:
    """The person says yes at the provider: what it adds to the callback address."""
    asked = {name: values[0] for name, values in parse_qs(urlsplit(login_url).query).items()}
    return {"code": _pack({"me": me, "asked": asked}), "state": asked["state"]}


def _token(provider: str, request: httpx.Request) -> httpx.Response:
    form = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
    given = (form.get("client_id"), form.get("client_secret"))
    if provider == "x":
        scheme, _, keys = request.headers["authorization"].partition(" ")
        assert scheme == "Basic"
        given = tuple(base64.b64decode(keys).decode().split(":"))
    try:
        asked = json.loads(base64.urlsafe_b64decode(form["code"]))["asked"]
    except ValueError:
        return httpx.Response(400, json={"error": "invalid_grant"})
    digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    fine = (
        given == (f"{provider}-id", f"{provider}-secret")
        and form["grant_type"] == "authorization_code"
        and form["redirect_uri"] == asked["redirect_uri"]
        and asked.get("code_challenge", challenge) == challenge
    )
    if not fine:
        return httpx.Response(400, json={"error": "invalid_grant"})
    return httpx.Response(200, json={"access_token": form["code"], "token_type": "bearer"})


def _answer(request: httpx.Request) -> httpx.Response:
    provider = HOSTS[request.url.host]
    if request.method == "POST":
        return _token(provider, request)
    token = request.headers["authorization"].removeprefix("Bearer ")
    return httpx.Response(200, json=json.loads(base64.urlsafe_b64decode(token))["me"])


TRANSPORT = httpx.MockTransport(_answer)
