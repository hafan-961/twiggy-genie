"""Asking Google, Facebook or X who someone is (OAuth 2.0, authorization code).

The browser goes to the provider and comes back with a code. The server swaps that for an access
token, asks once who this is, and forgets the token.
"""

import base64
import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from app.core.errors import AppError
from app.core.names import tidy_name

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Person:
    subject: str  # the provider's own id for them
    email: str | None
    name: str = ""


@dataclass(frozen=True)
class Provider:
    name: str
    authorize_url: str
    token_url: str
    me_url: str
    scope: str
    read: Callable[[dict], Person]
    pkce: bool = True
    keys_in_header: bool = False  # or in the form


PROVIDERS = {
    "google": Provider(
        name="Google",
        authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        me_url="https://openidconnect.googleapis.com/v1/userinfo",
        scope="openid email profile",
        read=lambda me: Person(
            me["sub"], me.get("email") if me.get("email_verified") else None, me.get("name")
        ),
    ),
    "facebook": Provider(
        name="Facebook",
        authorize_url="https://www.facebook.com/v27.0/dialog/oauth",
        token_url="https://graph.facebook.com/v27.0/oauth/access_token",
        me_url="https://graph.facebook.com/v27.0/me?fields=id,name,email",
        scope="public_profile,email",
        # No email if they signed up with a phone number, or didn't want to share it.
        read=lambda me: Person(me["id"], me.get("email"), me.get("name")),
        pkce=False,  # still in testing at Facebook; the secret and `state` protect this flow
    ),
    "x": Provider(
        name="X",
        authorize_url="https://x.com/i/oauth2/authorize",
        token_url="https://api.x.com/2/oauth2/token",
        me_url="https://api.x.com/2/users/me?user.fields=confirmed_email",
        # X wants tweet.read before it says who someone is. Nothing is read from their account.
        scope="users.read tweet.read users.email",
        read=lambda me: Person(
            me["data"]["id"], me["data"].get("confirmed_email"), me["data"].get("name")
        ),
        keys_in_header=True,
    ),
}


def login_url(
    provider: str, client_id: str, *, redirect_uri: str, state: str, verifier: str
) -> str:
    """Where to send the browser."""
    site = PROVIDERS[provider]
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": site.scope,
        "state": state,
    }
    if site.pkce:
        digest = hashlib.sha256(verifier.encode()).digest()
        query["code_challenge"] = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        query["code_challenge_method"] = "S256"
    return f"{site.authorize_url}?{urlencode(query)}"


def _json(response: httpx.Response) -> dict:
    if response.status_code != 200:
        # What is wrong with the set-up, such as "redirect_uri_mismatch". It holds no secrets.
        raise ValueError(f"{response.status_code} {response.text[:300]}")
    return response.json()


async def who_is(
    provider: str,
    keys: tuple[str, str],
    *,
    code: str,
    verifier: str,
    redirect_uri: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Person:
    site = PROVIDERS[provider]
    client_id, secret = keys
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
    }
    if site.pkce:
        form["code_verifier"] = verifier
    if not site.keys_in_header:
        form["client_secret"] = secret
    try:
        async with httpx.AsyncClient(timeout=10, transport=transport) as client:
            answer = await client.post(
                site.token_url, data=form, auth=keys if site.keys_in_header else None
            )
            access = {"Authorization": f"Bearer {_json(answer)['access_token']}"}
            person = site.read(_json(await client.get(site.me_url, headers=access)))
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as error:
        log.warning("Login with %s failed: %s: %s", site.name, type(error).__name__, error)
        raise AppError("LOGIN_FAILED", f"{site.name} couldn't log you in. Try again.") from error
    if not person.subject:
        raise AppError("LOGIN_FAILED", f"{site.name} couldn't log you in. Try again.")
    email = (person.email or "").strip().lower() or None
    return Person(str(person.subject), email, tidy_name(person.name or ""))
