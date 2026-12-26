"""Flow definition loaded from data (phases, gates, agents, card columns)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources


@dataclass(frozen=True)
class Flow:
    name: str
    agents: list
    tracks: dict
    gates: dict
    gate_documents: dict
    card_columns: list
    card_backward: list
    track_floor_risks: list

    def phases(self, track: str) -> list:
        if track not in self.tracks:
            raise KeyError(f"unknown track: {track}")
        return list(self.tracks[track]["phases"])

    def flags(self, track: str) -> list:
        return list(self.tracks[track]["flags"])

    def gate_for(self, phase: str) -> str | None:
        return self.gates.get(phase)

    def next_phase(self, track: str, phase: str) -> str | None:
        ph = self.phases(track)
        i = ph.index(phase)
        return ph[i + 1] if i + 1 < len(ph) else None


def load(name: str = "default") -> Flow:
    raw = json.loads(resources.files("nowuseeme").joinpath(f"flows/{name}.json").read_text(encoding="utf-8"))
    return Flow(name=raw["name"], agents=raw["agents"], tracks=raw["tracks"], gates=raw["gates"],
                gate_documents=raw["gate_documents"], card_columns=raw["card_columns"],
                card_backward=[tuple(x) for x in raw["card_backward"]], track_floor_risks=raw["track_floor_risks"])
