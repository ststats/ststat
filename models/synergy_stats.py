from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SynergyRosterMember:
    soop_id: str
    elo_id: int | None
    nickname: str
    role: str
    affiliation: str | None
    race: str | None
    tier: str | None
    modified_at: str | None
    gender: str | None = None
    birth_date: str | None = None


@dataclass(frozen=True)
class MonthlyLiveStats:
    balloons: int = 0
    broadcast_seconds: int = 0
    cumulative_viewers: int = 0
    # 뷰어십(시청자 수 × 방송 초). 풍고는 주지 않아 우리가 잰 값을 붙이고, 1일부터 재지 못한 달은 None
    viewership_seconds: int | None = None


@dataclass(frozen=True)
class SponsorStats:
    wins: int = 0
    losses: int = 0
