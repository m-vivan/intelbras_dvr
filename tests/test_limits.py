"""Nothing asked of the DVR or of this machine grows without an end."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.intelbras_dvr import dvr, playback
from custom_components.intelbras_dvr.dvr import IntelbrasClient


class _Video(playback.Playback):
    running: set = set()
    peak = 0
    fails = False

    async def async_start(self) -> None:
        _Video.running.add(self)
        _Video.peak = max(_Video.peak, len(_Video.running))
        await asyncio.sleep(0.01)
        if self.fails:
            _Video.running.discard(self)
            raise playback.PlaybackError("no video")

    async def async_close(self) -> None:
        _Video.running.discard(self)


@pytest.fixture(autouse=True)
def _clean():
    _Video.running = set()
    _Video.peak = 0


def _video(hass) -> _Video:
    return _Video(hass, None, 1, None, None)


async def test_a_burst_stays_within_the_limit(hass) -> None:
    results = await asyncio.gather(
        *(playback._open(hass, _video(hass)) for _ in range(20)), return_exceptions=True
    )
    assert _Video.peak == playback.MAX_SESSIONS
    assert sum(isinstance(item, _Video) for item in results) == playback.MAX_SESSIONS
    assert all(isinstance(item, (_Video, playback.PlaybackError)) for item in results)


async def test_one_after_another_the_oldest_gives_way(hass) -> None:
    videos = [await playback._open(hass, _video(hass)) for _ in range(playback.MAX_SESSIONS + 3)]
    assert _Video.running == set(videos[3:])


async def test_failures_give_their_place_back(hass) -> None:
    for _ in range(playback.MAX_SESSIONS + 1):
        video = _video(hass)
        video.fails = True
        with pytest.raises(playback.PlaybackError, match="no video"):
            await playback._open(hass, video)
    assert await playback._open(hass, _video(hass))


async def test_a_list_that_never_ends_is_cut() -> None:
    client = IntelbrasClient("10.0.50.2", "dvr-user", "dvr-pass")
    asked = 0

    async def get(_self, _cli, _url, **_kwargs):
        nonlocal asked
        asked += 1
        assert asked < 1000
        return SimpleNamespace(status_code=200, text="result=1" if asked == 1 else "OK\nfound=100")

    with patch.object(IntelbrasClient, "_get", get), patch("httpx.AsyncClient.get", AsyncMock()) as close:
        await client.find_recordings(1, datetime(2026, 1, 1), datetime(2026, 1, 2))
    assert asked == 2 + dvr._FIND_MAX_PAGES
    assert close.await_count == 2


async def test_old_days_leave_the_memory() -> None:
    client = IntelbrasClient("10.0.50.2", "dvr-user", "dvr-pass")
    client.find_recordings = AsyncMock(return_value=[])
    first = date(2026, 1, 1)
    for number in range(200):
        await client.day_recordings(1, first + timedelta(days=number), 600)
    assert len(client._day_cache) == dvr._MAX_CACHED_DAYS
    await client.day_recordings(1, first + timedelta(days=199), 600)
    assert client.find_recordings.await_count == 200
