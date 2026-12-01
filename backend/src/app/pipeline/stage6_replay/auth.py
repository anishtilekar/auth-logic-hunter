"""Turning a target's symbolic actors into real logged-in users before replay.

The seeded-race target identifies users by a plain header, so it needs nothing
here. crAPI uses real accounts and JWTs. Its signup takes a name, email, phone
number and password and needs no email verification to log in, so each actor
gets a fresh throwaway account per run and the login JWT fills
`ActorAuth.tokens`. Fresh accounts keep runs independent: the victim's objects
are always the ones this run created.
"""

import logging
import secrets
from collections.abc import Awaitable, Callable

import httpx

from app.pipeline.stage6_replay.targets import ReplayTarget

logger = logging.getLogger(__name__)

DEFAULT_ACTORS = ("victim", "attacker", "admin")


class AuthSetupError(RuntimeError):
    """The target's own signup or login didn't work, so replay can't act as its users."""


async def crapi_tokens(
    base_url: str, actors: tuple[str, ...] = DEFAULT_ACTORS, *, timeout_s: float = 15.0
) -> dict[str, str]:
    tokens: dict[str, str] = {}
    run_tag = secrets.token_hex(4)
    async with httpx.AsyncClient(base_url=base_url, timeout=timeout_s) as client:
        for n, actor in enumerate(actors):
            email = f"alh-{actor}-{run_tag}@example.com"
            password = f"Alh-{secrets.token_urlsafe(9)}1!"
            signup = await client.post(
                "/identity/api/auth/signup",
                json={
                    "name": f"alh-{actor}",
                    "email": email,
                    "number": f"9{secrets.randbelow(10**8):08d}{n}",
                    "password": password,
                },
            )
            if signup.status_code >= 400:
                raise AuthSetupError(
                    f"crAPI signup for {actor} failed: "
                    f"HTTP {signup.status_code} {signup.text[:200]}"
                )
            login = await client.post(
                "/identity/api/auth/login", json={"email": email, "password": password}
            )
            token = login.json().get("token") if login.status_code == 200 else None
            if not token:
                raise AuthSetupError(
                    f"crAPI login for {actor} failed: HTTP {login.status_code} {login.text[:200]}"
                )
            tokens[actor] = f"Bearer {token}"
    return tokens


async def vampi_tokens(
    base_url: str, actors: tuple[str, ...] = DEFAULT_ACTORS, *, timeout_s: float = 15.0
) -> dict[str, str]:
    """VAmPI needs its database populated once (/createdb, which resets it), then
    each actor registers and logs in; the login returns a raw JWT."""
    tokens: dict[str, str] = {}
    run_tag = secrets.token_hex(4)
    async with httpx.AsyncClient(base_url=base_url, timeout=timeout_s) as client:
        await client.get("/createdb")
        for actor in actors:
            username = f"alh-{actor}-{run_tag}"
            password = f"Alh-{secrets.token_urlsafe(9)}1!"
            reg = await client.post(
                "/users/v1/register",
                json={
                    "username": username,
                    "password": password,
                    "email": f"{username}@example.com",
                },
            )
            if reg.status_code >= 400:
                raise AuthSetupError(
                    f"VAmPI register for {actor} failed: HTTP {reg.status_code} {reg.text[:200]}"
                )
            login = await client.post(
                "/users/v1/login", json={"username": username, "password": password}
            )
            token = login.json().get("auth_token") if login.status_code == 200 else None
            if not token:
                raise AuthSetupError(
                    f"VAmPI login for {actor} failed: HTTP {login.status_code} {login.text[:200]}"
                )
            tokens[actor] = f"Bearer {token}"
    return tokens


async def _vampi(target: ReplayTarget) -> ReplayTarget:
    if target.auth.tokens:
        return target
    tokens = await vampi_tokens(target.base_url, timeout_s=target.timeout_s)
    return target.model_copy(update={"auth": target.auth.model_copy(update={"tokens": tokens})})


async def _crapi(target: ReplayTarget) -> ReplayTarget:
    if target.auth.tokens:  # tokens supplied explicitly win over automation
        return target
    tokens = await crapi_tokens(target.base_url, timeout_s=target.timeout_s)
    logger.info("crAPI replay: logged in fresh accounts for %s", ", ".join(tokens))
    auth = target.auth.model_copy(update={"tokens": tokens})
    return target.model_copy(update={"auth": auth})


AUTH_PROVIDERS: dict[str, Callable[[ReplayTarget], Awaitable[ReplayTarget]]] = {
    "crapi": _crapi,
    "vampi": _vampi,
}


async def authenticate(target_name: str, target: ReplayTarget) -> ReplayTarget:
    """Return `target` with real credentials for its actors, if the target needs any."""
    provider = AUTH_PROVIDERS.get(target_name)
    return await provider(target) if provider else target
