"""Signing in to the Glowmarkt API."""

from __future__ import annotations

from glowmarkt import BrightClient
import requests

# Seconds to wait for the sign-in request. pyglowmarkt sets no timeout at all.
AUTH_TIMEOUT = 30


class CannotConnect(Exception):
    """Glowmarkt could not be reached, or failed to answer the sign-in."""


class InvalidAuth(Exception):
    """Glowmarkt rejected the email address or password."""


class GlowClient(BrightClient):
    """pyglowmarkt's client, with sign-in errors that say what went wrong.

    pyglowmarkt raises a bare ``RuntimeError`` for every failed sign-in, so a
    wrong password and a Glowmarkt outage look the same. Home Assistant needs
    to tell them apart: a wrong password should ask the user to sign in again,
    an outage should be retried.
    """

    def authenticate(self) -> str:
        """Sign in and return a token, raising InvalidAuth or CannotConnect."""
        try:
            resp = self.session.post(
                f"{self.url}auth",
                headers={"applicationId": self.application},
                json={"username": self.username, "password": self.password},
                timeout=AUTH_TIMEOUT,
            )
        except requests.RequestException as ex:
            raise CannotConnect(str(ex)) from ex

        # Glowmarkt does not document its sign-in error codes. A client error
        # will not go away by retrying, so it is treated as rejected details.
        if resp.status_code in (400, 401, 403):
            raise InvalidAuth(f"HTTP {resp.status_code}")
        if resp.status_code != 200:
            raise CannotConnect(f"HTTP {resp.status_code}")
        try:
            body = resp.json()
        except ValueError as ex:
            raise CannotConnect("Sign-in response was not JSON") from ex
        if not body.get("valid") or not body.get("token"):
            raise InvalidAuth("Sign-in was not accepted")
        return body["token"]
