"""Câmera Tapo simulada: login cifrado, lista e download em MPEG-TS, com as regras da de verdade.

Sozinha (python tests/fake_tapo.py PORTA_COMANDOS PORTA_VIDEO SENHA) serve ao Home Assistant de teste.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from homeassistant.util import dt as dt_util

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from custom_components.intelbras_dvr.tapo import _aes, decrypt, encrypt, local

FPS = 15
GOP = 2
VIDEO, SOUND, TABLE = 0x44, 0x45, 0x12
# O relógio interno da câmera não tem relação com a hora.
CLOCK = 955.406


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest().upper()


def md5(data: str) -> str:
    return hashlib.md5(data.encode()).hexdigest()


def footage(size: str = "320x180", seconds: int = 20) -> list[list[bytes]]:
    """Grupos de quadros H.264, cada um começando por um quadro-chave."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:r={FPS}:d={seconds}",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-x264-params",
         f"keyint={FPS * GOP}:min-keyint={FPS * GOP}:scenecut=0:bframes=0:repeat-headers=1:aud=1",
         "-f", "h264", "-"], capture_output=True, check=True).stdout
    cuts = [m.start() for m in re.finditer(b"\x00\x00\x00\x01\x09", raw)] + [len(raw)]
    frames = [raw[a:b] for a, b in zip(cuts, cuts[1:])]
    return [frames[i:i + FPS * GOP] for i in range(0, len(frames), FPS * GOP)]


def packets(pid: int, body: bytes) -> bytes:
    """Um corpo em pacotes de 188 bytes, com o enchimento no campo de adaptação."""
    out = bytearray()
    first = True
    while body:
        part, body = body[:184], body[184:]
        head = bytes([0x47, (0x40 if first else 0) | pid >> 8, pid & 255])
        spare = 184 - len(part)
        if spare:
            fill = bytes([spare - 1]) + (b"\x00" + b"\xff" * (spare - 2) if spare > 1 else b"")
            out += head + b"\x30" + fill + part
        else:
            out += head + b"\x10" + part
        first = False
    return bytes(out)


def pes(kind: int, at: float, data: bytes) -> bytes:
    t = round(at * 90000)
    stamp = bytes([0x21 | t >> 29 & 14, t >> 22 & 255, 1 | t >> 14 & 254, t >> 7 & 255, 1 | t << 1 & 254])
    return b"\x00\x00\x01" + bytes([kind, 0, 0, 0x80, 0x80, 5]) + stamp + data


def tables() -> bytes:
    programs = bytes([0, 0xB0, 13, 0, 1, 0xC1, 0, 0, 0, 1, 0xE0 | TABLE >> 8, TABLE & 255]) + bytes(4)
    streams = bytes([0x91, 0xE0, SOUND, 0xF0, 0, 0x1B, 0xE0, VIDEO, 0xF0, 0])
    detail = bytes([2, 0xB0, 13 + len(streams), 0, 1, 0xC1, 0, 0, 0xE0, VIDEO, 0xF0, 0]) + streams + bytes(4)
    return packets(0, b"\x00" + programs) + packets(TABLE, b"\x00" + detail)


def certificate(folder: str) -> ssl.SSLContext:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "TP-Link")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=9))
            .sign(key, hashes.SHA256()))
    path = os.path.join(folder, "c.pem")
    with open(path, "wb") as file:
        file.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(path)
    return context


class FakeTapo:
    def __init__(self, gops, password: str, files: list[tuple[int, int]], media_hash: str = "sha256") -> None:
        self.gops = gops
        self.password = password
        self.files = files
        self.media_hash = media_hash
        self.logins = 0
        self.wrong = 0
        self.searches = 0
        self.media_refused = 0
        self.downloads: list[tuple[int, int]] = []
        self.sent_gops = 0
        self.unacked = 0
        self.open = 0
        self.together = 0
        self.busy = 0
        self.expired_code = -40401
        self.drop_after: int | None = None
        self.methods: set[str] = set()
        self.user = "11"
        self._session: dict | None = None
        self._nonce = "0123456789ABCDEF"
        self._runner = None
        self._media = None

    async def start(self, control: int = 0, media: int = 0) -> tuple[int, int]:
        app = web.Application()
        app.router.add_post("/", self._login)
        app.router.add_post("/stok={stok}/ds", self._command)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        with tempfile.TemporaryDirectory() as folder:
            site = web.TCPSite(self._runner, "127.0.0.1", control, ssl_context=certificate(folder))
            await site.start()
        self._media = await asyncio.start_server(self._stream, "127.0.0.1", media, limit=2 ** 20)
        return self._runner.addresses[0][1], self._media.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        self._media.close()
        await self._runner.cleanup()

    def expire(self) -> None:
        self._session = None

    async def _login(self, request) -> web.Response:
        asked = (await request.json())["params"]
        mine, secret, nonce = asked["cnonce"], sha(self.password), self._nonce
        if "digest_passwd" not in asked:
            return web.json_response({"error_code": -40413, "result": {"data": {
                "code": -40413, "encrypt_type": ["3"], "nonce": nonce,
                "device_confirm": sha(mine + secret + nonce) + nonce + mine}}})
        if asked["digest_passwd"] != sha(secret + mine + nonce) + mine + nonce:
            self.wrong += 1
            return web.json_response({"error_code": -40411}, status=401)
        self.logins += 1
        base = sha(mine + secret + nonce)
        key, start = (hashlib.sha256((k + mine + nonce + base).encode()).digest()[:16] for k in ("lsk", "ivb"))
        self._session = {"cipher": _aes(key, start), "tag": sha(secret + mine), "seq": 500}
        return web.json_response({"error_code": 0, "result": {
            "stok": f"s{self.logins}", "start_seq": 500, "user_group": "root"}})

    async def _command(self, request) -> web.Response:
        text = await request.text()
        session = self._session
        if session is None or request.match_info["stok"] != f"s{self.logins}":
            return web.json_response({"error_code": self.expired_code})
        sequence = request.headers["Seq"]
        assert int(sequence) == session["seq"]
        assert request.headers["Tapo_tag"] == sha(session["tag"] + text + sequence)
        session["seq"] += 1
        inner = json.loads(decrypt(session["cipher"], base64.b64decode(json.loads(text)["params"]["request"])))
        (asked,) = inner["params"]["requests"]
        self.methods.add(asked["method"])
        if asked["method"] == "getUserID":
            answer = {"error_code": 0, "result": {"user_id": self.user}}
        else:
            self.searches += 1
            query = asked["params"]["playback"]["search_video_utility"]
            if query["id"] != self.user:
                answer = {"error_code": -71103}
            else:
                day = [f for f in self.files if query["date"] in {f"{local(t):%Y%m%d}" for t in f}]
                answer = {"error_code": 0, "result": {"playback": {"search_video_results": [
                    {f"search_video_results_{n}": {"startTime": a, "endTime": b, "vedio_type": 2}}
                    for n, (a, b) in enumerate(day, 1)]}}}
        body = {"error_code": 0, "result": {"responses": [{"method": asked["method"], **answer}]}}
        sealed = base64.b64encode(encrypt(session["cipher"], json.dumps(body).encode())).decode()
        return web.json_response({"error_code": 0, "result": {"response": sealed}})

    async def _stream(self, reader, writer) -> None:
        self.open += 1
        self.together = max(self.together, self.open)
        try:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b'HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Digest realm="TP-Link IP-Camera",'
                         b'algorithm=MD5,qop="auth",nonce="abc123",opaque="64943214654649846565646421",'
                         b'encrypt_type="3"\r\nContent-Length: 0\r\n\r\n')
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
            got = dict(re.findall(r'(\w+)="?([^",\r]+)"?', head.split("Authorization:")[1]))
            secret = hashlib.new(self.media_hash, self.password.encode()).hexdigest().upper()
            proof = md5(f"{md5(f'admin:TP-Link IP-Camera:{secret}')}:abc123:{got['nc']}:{got['cnonce']}:auth:"
                        + md5("POST:/stream"))
            if got["response"] != proof:
                self.media_refused += 1
                writer.write(b"HTTP/1.1 401 Unauthorized\r\n\r\n")
                await writer.drain()
                return
            writer.write(b'HTTP ERROR 401HTTP/1.0 200 OK\r\nKey-Exchange: cipher="AES_128_CBC" username="admin" '
                         b'padding="PKCS7_16" algorithm="MD5" nonce="k3y"\r\n'
                         b"Content-Type: multipart/mixed;boundary=--device-stream-boundary--\r\n\r\n")
            cipher = _aes(hashlib.md5(f"k3y:{secret}".encode()).digest(), hashlib.md5(b"admin:k3y").digest())
            asked = json.loads((await self._part(reader))[1])["params"]["download"]
            if asked["client_id"] != self.user:
                body = b'{"type":"response","seq":1,"params":{"error_code":-71103}}'
                writer.write(b"----device-stream-boundary--\r\nContent-Type: application/json\r\nContent-Length: "
                             + str(len(body)).encode() + b"\r\n\r\n" + body)
                await writer.drain()
                return
            await self._play(reader, writer, cipher, int(asked["start_time"]), int(asked["end_time"]))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.open -= 1
            writer.close()

    @staticmethod
    async def _part(reader) -> tuple[str, bytes]:
        await reader.readuntil(b"--client-stream-boundary--\r\n")
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        size = int(re.search(r"Content-Length: (\d+)", head)[1])
        return head, await reader.readexactly(size)

    async def _play(self, reader, writer, cipher, begin: int, end: int) -> None:
        def send(kind: str, data: bytes, extra: str = "", sealed: bool = False) -> None:
            writer.write(f"\r\n----device-stream-boundary--\r\nContent-Type: {kind}\r\nX-If-Encrypt: {int(sealed)}\r\n"
                         f"{extra}Content-Length: {len(data)}\r\n\r\n".encode() + data)

        if self.busy:
            self.busy -= 1
            send("application/json", b'{"type":"response","seq":1,"params":{"error_code":-52405}}')
            await writer.drain()
            return
        self.downloads.append((begin, end))
        send("application/json", b'{"type":"response","seq":1,"params":{"error_code":0,"session_id":"9"}}')
        file = next(f for f in self.files if f[0] <= begin < f[1])
        at = file[0] + (begin - file[0]) // GOP * GOP
        sequence = 0
        stream = tables()
        while at < end:
            for index, data in enumerate(self.gops[at // GOP % len(self.gops)]):
                moment = CLOCK + (at - self.files[0][0]) + index / FPS
                stream += packets(VIDEO, pes(0xE0, moment, data)) + packets(SOUND, pes(0xC0, moment, bytes(533)))
            while len(stream) >= 188 * 7:
                sequence += 1
                send("video/mp2t", encrypt(cipher, stream[:188 * 7]),
                     f"X-Session-Id: 9\r\nX-Data-Sequence: {sequence}\r\n", True)
                stream = stream[188 * 7:]
                if sequence % 200 == 0:
                    await writer.drain()
                    # A de verdade só continua depois de ouvir que chegou.
                    head, _ = await self._part(reader)
                    assert f"X-Data-Received: {sequence}" in head
                    self.unacked += 1
            self.sent_gops += 1
            if self.drop_after is not None and self.sent_gops >= self.drop_after:
                self.drop_after = None
                writer.transport.abort()
                return
            await writer.drain()
            await asyncio.sleep(0.002)
            at += GOP
        if stream:
            send("video/mp2t", encrypt(cipher, stream), f"X-Session-Id: 9\r\nX-Data-Sequence: {sequence + 1}\r\n", True)
        send("application/json", b'{"type":"notification","params":{"event_type":"stream_status","status":"finished"}}')
        await writer.drain()


async def _main() -> None:
    dt_util.set_default_time_zone(datetime.now().astimezone().tzinfo)
    now = int(time.time())
    # Movimentos de 66 s a 3 min, ao longo dos três últimos dias.
    files = [(at, at + 66 + at // 60 % 114) for at in range(now - 3 * 86400, now - 300, 2700)]
    fake = FakeTapo(footage("2560x1440", 20), sys.argv[3], files)
    await fake.start(int(sys.argv[1]), int(sys.argv[2]))
    print("pronta", flush=True)
    while True:
        await asyncio.sleep(5)
        print(f"entradas={fake.logins} erradas={fake.wrong} buscas={fake.searches} abertas={fake.open} "
              f"juntas={fake.together} pedidos={len(fake.downloads)} enviados={fake.sent_gops}", flush=True)


if __name__ == "__main__":
    asyncio.run(_main())
