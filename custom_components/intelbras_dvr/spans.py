"""Trechos do dia em segundos desde a meia-noite, como a linha do tempo os usa."""
from __future__ import annotations

from datetime import datetime


def merged(spans, midnight: datetime, gap: int) -> list[list[int]]:
    """Seconds since midnight, joined when closer than the gap."""
    ranges: list[list[int]] = []
    for start, end in sorted(spans):
        begin = max(0, int((start - midnight).total_seconds()))
        finish = min(86400, int((end - midnight).total_seconds()))
        if finish <= begin:
            continue
        if ranges and begin <= ranges[-1][1] + gap:
            ranges[-1][1] = max(ranges[-1][1], finish)
        else:
            ranges.append([begin, finish])
    return ranges


def joined(ranges: list[list[int]], second: float) -> float:
    """Quanto há gravado antes de um segundo do dia: a posição dele no vídeo emendado."""
    total = 0.0
    for begin, finish in ranges:
        if second <= begin:
            break
        total += min(second, finish) - begin
    return total
