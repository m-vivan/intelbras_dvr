"""Câmera iCSee simulada: login, lista paginada e download, com os defeitos da de verdade.

Sozinha (python tests/fake_icsee.py PORTA) serve ao Home Assistant de teste.
"""
from __future__ import annotations

import asyncio
import json
import re
import struct
import subprocess
import sys
import time
from datetime import datetime, timedelta

HEADER = struct.Struct("<BBBBIIBBHI")
TIME = "%Y-%m-%d %H:%M:%S"
# A câmera anuncia 12 quadros por segundo e grava um pouco mais.
SAID_FPS = 12
FPS = 12.5
GOP = 2
PER_GOP = int(FPS * GOP)


def footage(size: str = "288x324", seconds: int = 20) -> list[list[bytes]]:
    """Grupos de quadros H.265, cada um começando por um quadro-chave."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:r={FPS}:d={seconds}",
         "-c:v", "libx265", "-preset", "ultrafast", "-x265-params",
         f"keyint={PER_GOP}:min-keyint={PER_GOP}:scenecut=0:bframes=0:repeat-headers=1:aud=1:log-level=none",
         "-f", "hevc", "-"], capture_output=True, check=True).stdout
    cuts = [m.start() for m in re.finditer(b"\x00\x00\x00\x01\x46\x01", raw)] + [len(raw)]
    frames = [raw[a:b] for a, b in zip(cuts, cuts[1:])]
    return [frames[i:i + PER_GOP] for i in range(0, len(frames), PER_GOP)]


class FakeCamera:
    def __init__(self, gops, password_hash: str, clock=datetime.now) -> None:
        self.gops = gops
        self.password_hash = password_hash
        self.clock = clock
        self.logins = 0
        self.searches = 0
        self.open = 0
        self.sent_gops = 0
        # Como a de verdade: uma reprodução por vez, e o que a derruba fica anotado.
        self.playing: set[object] = set()
        self.refused = 0
        self.at_start = 0
        self.reused = 0
        self.aborted = 0
        self.stalled = 0
        self.together = 0
        self.stuck_until = 0.0
        self.claims: list[tuple[str, str]] = []
        self.writes: set[str] = set()
        self.drop_after: int | None = None
        self.server = None
        self.pause = 0.002

    async def start(self, port: int = 0) -> int:
        self.server = await asyncio.start_server(self._client, "127.0.0.1", port)
        return self.server.sockets[0].getsockname()[1]

    def files(self, begin: datetime, end: datetime):
        """Um arquivo a cada 10 min, com buraco das 3h às 4h e movimento aos 20 de cada hora."""
        at = begin.replace(minute=begin.minute // 10 * 10, second=0)
        while at <= end and at < self.clock():
            stop = min(at + timedelta(minutes=10), self.clock().replace(microsecond=0))
            if at.hour != 3 and stop > at:
                kind = "M" if at.minute == 20 else "R"
                yield {
                    "FileName": f"/idea0/{at:%Y-%m-%d}/001/{at:%H.%M.%S}-{stop:%H.%M.%S}[{kind}][@{at.hour * 60 + at.minute:x}][0].h264",
                    "BeginTime": at.strftime(TIME), "EndTime": stop.strftime(TIME),
                    "FileLength": "0x00001000", "DiskNo": 0, "SerialNo": 0,
                }
            at += timedelta(minutes=10)

    async def _client(self, reader, writer) -> None:
        self.open += 1
        self.together = max(self.together, self.open)
        playing = None
        used = False
        me = object()

        def send(message: int, body) -> None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode() + b"\n\x00"
            writer.write(HEADER.pack(0xFF, 1, 0, 0, 7, 0, 0, 0, message, len(data)) + data)

        async def play(begin: datetime, end: datetime) -> None:
            stamp = int(begin.timestamp()) // GOP * GOP
            carry = b""
            while stamp < end.timestamp():
                when = datetime.fromtimestamp(stamp)
                packed = ((when.year - 2000) << 26 | when.month << 22 | when.day << 17
                          | when.hour << 12 | when.minute << 6 | when.second)
                for index, data in enumerate(self.gops[stamp // GOP % len(self.gops)]):
                    if index == 0:
                        head = b"\x00\x00\x01\xfc" + struct.pack("<BBBBII", 3, SAID_FPS, 36, 40, packed, len(data))
                    else:
                        head = b"\x00\x00\x01\xfd" + struct.pack("<I", len(data))
                    carry += head + data
                carry += b"\x00\x00\x01\xfa\x0e\x02" + struct.pack("<H", 160) + bytes(160)
                # Pacotes que não respeitam a divisa dos quadros.
                while len(carry) >= 5000:
                    send(1426, carry[:5000])
                    carry = carry[5000:]
                self.sent_gops += 1
                if self.drop_after is not None and self.sent_gops >= self.drop_after:
                    self.drop_after = None
                    self.playing.discard(me)
                    writer.transport.abort()
                    return
                began = time.monotonic()
                await writer.drain()
                self.stalled += time.monotonic() - began > 1
                await asyncio.sleep(self.pause)
                stamp += GOP
            if carry:
                send(1426, carry)
            send(1426, b"")
            self.playing.discard(me)
            await writer.drain()

        try:
            while True:
                head = HEADER.unpack(await reader.readexactly(20))
                message = head[8]
                asked = json.loads((await reader.readexactly(head[9])).rstrip(b"\x00\n") or b"{}")
                if message == 1000:
                    self.logins += 1
                    good = asked["PassWord"] == self.password_hash and asked["UserName"] == "usuario"
                    send(1001, {"Ret": 100 if good else 203, "SessionID": "0x00000007", "AliveInterval": 20})
                elif message == 1006:
                    send(1007, {"Ret": 100, "Name": "KeepAlive"})
                elif message == 1440:
                    self.searches += 1
                    query = asked["OPFileQuery"]
                    begin, end = (datetime.strptime(query[k], TIME) for k in ("BeginTime", "EndTime"))
                    page = [f for f in self.files(begin, end)][:64]
                    send(1441, {"Ret": 100, "OPFileQuery": page} if page else {"Ret": 109})
                elif message == 1424:
                    what = asked["OPPlayBack"]
                    # A de verdade recusa os primeiros segundos do arquivo.
                    day, _, name = what["Parameter"]["FileName"].split("/")[2:]
                    first = datetime.strptime(f"{day} {name[:8]}", "%Y-%m-%d %H.%M.%S")
                    if datetime.strptime(what["StartTime"], TIME) < first + timedelta(seconds=5):
                        self.at_start += 1
                        send(1425, {"Ret": 103})
                    elif used:
                        # E o segundo arquivo pedido na mesma conexão.
                        self.reused += 1
                        send(1425, {"Ret": 103})
                    elif self.playing - {me} or time.monotonic() < self.stuck_until:
                        self.refused += 1
                        send(1425, {"Ret": 103})
                    else:
                        used = True
                        self.playing.add(me)
                        self.claims.append((what["Parameter"]["FileName"], what["StartTime"]))
                        send(1425, {"Ret": 100})
                elif message == 1420:
                    what = asked["OPPlayBack"]
                    if playing:
                        playing.cancel()
                    if what["Action"] == "DownloadStop":
                        self.playing.discard(me)
                    if what["Action"] == "DownloadStart":
                        playing = asyncio.create_task(
                            play(*(datetime.strptime(what[k], TIME) for k in ("StartTime", "EndTime"))))
                else:
                    self.writes.add(str(message))
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.open -= 1
            self.aborted += me in self.playing
            self.playing.discard(me)
            if playing:
                playing.cancel()
            writer.close()


async def _main() -> None:
    fake = FakeCamera(footage("2304x2592", 20), sys.argv[2])
    await fake.start(int(sys.argv[1]))
    print("pronta", flush=True)
    while True:
        await asyncio.sleep(5)
        print(f"logins={fake.logins} buscas={fake.searches} abertas={fake.open} "
              f"cortadas={fake.aborted} travadas={fake.stalled} recusas={fake.refused} juntas={fake.together} "
              f"trechos={len(fake.claims)} enviados={fake.sent_gops} outros={sorted(fake.writes)}", flush=True)


if __name__ == "__main__":
    asyncio.run(_main())
