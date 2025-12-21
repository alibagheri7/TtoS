from __future__ import annotations
from typing import Literal, Dict, Set
from pydantic import BaseModel, Field, field_validator


class CPUSettings(BaseModel):
    max_threads: int = Field(default=4, ge=1)
    priority: Literal["Low", "Below Normal", "Normal"] = "Normal"


class AppSettings(BaseModel):
    cpu: CPUSettings = Field(default_factory=CPUSettings)


class PartSelections(BaseModel):
    # part number -> set of pages (1-indexed)
    parts: Dict[int, Set[int]] = Field(default_factory=lambda: {1: set()})

    @field_validator("parts")
    @classmethod
    def _normalize(cls, v: Dict[int, Set[int]]):
        # Coerce lists to sets and drop non-positive pages
        out: Dict[int, Set[int]] = {}
        for k, val in (v or {}).items():
            try:
                num = int(k)
            except Exception:
                continue
            out[num] = {
                p
                for p in (set(val) if isinstance(val, (set, list, tuple)) else set())
                if isinstance(p, int) and p > 0
            }
        if not out:
            out = {1: set()}
        # ensure consecutive keys start at 1
        keys = sorted(out.keys())
        remap = {old: i+1 for i, old in enumerate(keys)}
        return {remap[k]: set(sorted(v)) for k, v in out.items()}

