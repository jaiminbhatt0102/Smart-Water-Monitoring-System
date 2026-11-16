"""Alert engine with debounce (raise_after) and hysteresis (clear_after) per device and per alert type."""
from __future__ import annotations
from dataclasses import dataclass, field

MESSAGES = {
    "leakage": "The flow difference between inlet and outlet is higher than expected, so water is being lost. Check the pipe for leakage.",
    "blockage": "Flow is far below normal on both sensors. Check the pipe for a blockage.",
    "high_temp": "The temperature is too high for direct use. Take the water out, store it, and use it after it cools.",
    "bad_quality": "The water is not good to use. Clean the water container or replace the water.",
}
TITLES = {"leakage": "Possible leakage", "blockage": "Possible blockage",
          "high_temp": "Water too hot", "bad_quality": "Poor water quality"}


@dataclass
class _State:
    active: bool = False
    pos: int = 0
    neg: int = 0


@dataclass
class AlertEngine:
    raise_after: int = 3
    clear_after: int = 5
    _states: dict = field(default_factory=dict)

    def _st(self, device: str, label: str) -> _State:
        return self._states.setdefault((device, label), _State())

    def update(self, device: str, flags: dict[str, int]) -> list[dict]:
        """Feed ONE sample's flags. Returns transition events [{type, state: raised|cleared, message}]."""
        events = []
        for label, v in flags.items():
            s = self._st(device, label)
            if v:
                s.pos, s.neg = s.pos + 1, 0
                if not s.active and s.pos >= self.raise_after:
                    s.active = True
                    events.append({"type": label, "state": "raised", "message": MESSAGES.get(label, label)})
            else:
                s.neg, s.pos = s.neg + 1, 0
                if s.active and s.neg >= self.clear_after:
                    s.active = False
                    events.append({"type": label, "state": "cleared", "message": f"{TITLES.get(label, label)} cleared."})
        return events

    def active(self, device: str) -> list[dict]:
        return [{"type": lab, "title": TITLES.get(lab, lab), "message": MESSAGES.get(lab, lab)}
                for (dev, lab), s in self._states.items() if dev == device and s.active]
