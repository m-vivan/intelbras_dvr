"""RPC2, the protocol of the DVR's own web page: the only door to its person detection."""
from __future__ import annotations

import hashlib
from typing import Any

import httpx

_CLIENT = {"clientType": "Web3.0", "loginType": "Direct"}


class RpcError(Exception):
    """The DVR did not answer the way its web page expects."""


class RpcRefused(RpcError):
    """The DVR refused the user or the password."""


def _md5(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest().upper()  # noqa: S324


class RpcSession:
    """One login, a few questions, one logout."""

    def __init__(self, base: str, username: str, password: str, timeout: float = 20.0) -> None:
        self._username = username
        self._password = password
        self._session: Any = None
        self._id = 0
        self._http = httpx.AsyncClient(base_url=base, timeout=timeout, verify=False)

    async def __aenter__(self) -> "RpcSession":
        try:
            await self._login()
        except BaseException:
            await self._http.aclose()
            raise
        return self

    async def __aexit__(self, *_exc) -> None:
        try:
            await self.call("global.logout")
        except RpcError:
            pass
        finally:
            await self._http.aclose()

    async def _login(self) -> None:
        user = {"userName": self._username, **_CLIENT}
        hello = await self.call("global.login", {**user, "password": ""}, path="/RPC2_Login")
        self._session = hello.get("session")
        given = hello.get("params") or {}
        if not self._session or "realm" not in given or "random" not in given:
            raise RpcError("no RPC2 login on this DVR")
        secret = _md5(f"{self._username}:{given['realm']}:{self._password}")
        answer = await self.call(
            "global.login",
            {
                **user,
                "password": _md5(f"{self._username}:{given['random']}:{secret}"),
                "authorityType": given.get("encryption", "Default"),
            },
            path="/RPC2_Login",
        )
        if not answer.get("result"):
            raise RpcRefused("RPC2 login refused")

    async def call(
        self, method: str, params: Any = None, obj: Any = None, path: str = "/RPC2"
    ) -> dict[str, Any]:
        self._id += 1
        body: dict[str, Any] = {"method": method, "params": params, "id": self._id}
        if self._session is not None:
            body["session"] = self._session
        if obj is not None:
            body["object"] = obj
        try:
            answer = (await self._http.post(path, json=body)).json()
        except (httpx.HTTPError, ValueError) as err:
            raise RpcError(f"{method}: {err}") from err
        if not isinstance(answer, dict):
            raise RpcError(f"{method}: unexpected answer")
        return answer
