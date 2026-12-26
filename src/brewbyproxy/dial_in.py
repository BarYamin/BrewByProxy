"""Dial-in log: per-bean recipes and a taste-first "what to change next" coach.

The coach follows the usual espresso dial-in method (as taught by e.g. James Hoffmann):

* keep the dose fixed and weigh it, so the brew ratio (yield / dose) is known,
* taste decides; the shot time and flow only explain *why* it tastes that way,
* sour / thin means under-extracted: grind finer, or let it run longer (higher ratio),
* bitter / harsh / drying means over-extracted: grind coarser, or stop earlier (lower ratio),
* strength (weak / strong) is set by the ratio,
* change one variable per shot, and fix puck prep first when the shot channels.

Every recommendation is per bean: a shot is only compared with earlier shots of the same bean, and
each bean keeps its own recipe (dose in, grind, best shot).
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

from .shot_tracker import DIAL_IN_STRENGTHS as STRENGTHS, DIAL_IN_TASTES as TASTES  # noqa: E402,F401

RATIO_RANGE = (1.5, 3.0)  # espresso; outside this it is a ristretto-plus or a lungo
TIME_RANGE_S = (25.0, 35.0)  # from first drop / pump start; a guide, not a goal
YIELD_STEP_G = 3.0  # "run it a little longer / shorter"
BEAN_REST_MIN_DAYS = 5  # fresher beans degas; shots run fast and taste sharp
BEAN_STALE_DAYS = 45
MAX_BEANS = 50
MAX_NAME = 48
MAX_GRIND = 12


def _clean_text(raw: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(raw or "")).strip()[:limit]


def _parse_date(raw: Any) -> Optional[str]:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError as exc:
        raise ValueError(f"roast_date must be YYYY-MM-DD, got {raw!r}") from exc


def _parse_dose(raw: Any) -> Optional[float]:
    if raw is None or raw == "":
        return None
    try:
        dose = round(float(raw), 1)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"dose_in_g must be a number, got {raw!r}") from exc
    if not 5.0 <= dose <= 30.0:
        raise ValueError("dose_in_g must be between 5 and 30 g")
    return dose


def brew_ratio(final_weight_g: Any, dose_in_g: Any) -> Optional[float]:
    try:
        dose = float(dose_in_g)
        out = float(final_weight_g)
    except (TypeError, ValueError):
        return None
    if dose <= 0:
        return None
    return round(out / dose, 2)


def bean_age_days(roast_date: Optional[str], on: date) -> Optional[int]:
    if not roast_date:
        return None
    try:
        return (on - date.fromisoformat(roast_date)).days
    except ValueError:
        return None


def step_grind(grind: Optional[str], finer: bool, finer_is_lower: bool = True, steps: int = 1) -> Optional[str]:
    """Next grind setting one (or more) steps finer/coarser, or None when the setting is not numeric."""
    text = (grind or "").strip().replace(",", ".")
    if not re.fullmatch(r"-?\d+(\.\d+)?", text):
        return None
    decimals = len(text.split(".")[1]) if "." in text else 0
    unit = 10 ** -decimals if decimals else 1
    direction = -1 if finer == finer_is_lower else 1
    value = float(text) + direction * unit * steps
    return f"{value:.{decimals}f}"


@dataclass
class Bean:
    bean_id: str
    name: str
    roast_date: Optional[str] = None
    dose_in_g: Optional[float] = None
    grind: str = ""
    best_shot_id: Optional[str] = None
    archived: bool = False
    created_at: str = ""

    def to_dict(self, today: Optional[date] = None) -> dict[str, Any]:
        out = asdict(self)
        out["id"] = out.pop("bean_id")
        out["age_days"] = bean_age_days(self.roast_date, today or date.today())
        return out

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Optional["Bean"]:
        try:
            return cls(
                bean_id=str(raw["id"]),
                name=_clean_text(raw.get("name"), MAX_NAME) or "Beans",
                roast_date=_parse_date(raw.get("roast_date")),
                dose_in_g=_parse_dose(raw.get("dose_in_g")),
                grind=_clean_text(raw.get("grind"), MAX_GRIND),
                best_shot_id=str(raw["best_shot_id"]) if raw.get("best_shot_id") else None,
                archived=bool(raw.get("archived", False)),
                created_at=str(raw.get("created_at") or ""),
            )
        except (KeyError, ValueError):
            return None


DEFAULT_BEAN_NAME = "House beans"


@dataclass
class BeanLibrary:
    """Beans with their current recipe, the active bean, and the grinder's direction (beans.json)."""

    path: Optional[Path] = None
    beans: list[Bean] = field(default_factory=list)
    active_id: Optional[str] = None
    finer_is_lower: bool = True

    @classmethod
    def _read(cls, path: Optional[Path]) -> "BeanLibrary":
        lib = cls(path=path)
        if path is None or not path.exists():
            return lib
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("Could not read bean library %s: %s", path, exc)
            return lib
        lib.beans = [b for b in (Bean.from_dict(x) for x in raw.get("beans", []) if isinstance(x, dict)) if b]
        lib.active_id = raw.get("active_id") if any(b.bean_id == raw.get("active_id") for b in lib.beans) else None
        lib.finer_is_lower = bool(raw.get("finer_is_lower", True))
        return lib

    @classmethod
    def load(cls, path: Optional[Path]) -> "BeanLibrary":
        lib = cls._read(path)
        if lib._ensure_active():
            lib.save()
        return lib

    def _ensure_active(self, now: Optional[datetime] = None) -> bool:
        """There is always an active bean: people who never set up beans brew one "House beans".

        Returns True when the library changed (an open bean was selected or the default created).
        """
        current = self.active
        if current is not None and not current.archived:
            return False
        open_beans = [b for b in self.beans if not b.archived]
        if open_beans:
            self.active_id = open_beans[0].bean_id
            return True
        recipe = current or (self.beans[0] if self.beans else None)
        bean = Bean(
            bean_id=uuid.uuid4().hex[:12],
            name=DEFAULT_BEAN_NAME,
            dose_in_g=recipe.dose_in_g if recipe else None,
            grind=recipe.grind if recipe else "",
            created_at=(now or datetime.now()).isoformat(timespec="seconds"),
        )
        self.beans.insert(0, bean)
        self.active_id = bean.bean_id
        return True

    def save(self) -> None:
        if self.path is None:
            return
        payload = {
            "active_id": self.active_id,
            "finer_is_lower": self.finer_is_lower,
            "beans": [b.to_dict() for b in self.beans],
        }
        for b in payload["beans"]:
            b.pop("age_days", None)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            log.warning("Could not save bean library %s: %s", self.path, exc)

    @property
    def active(self) -> Optional[Bean]:
        return self.get(self.active_id)

    def get(self, bean_id: Optional[str]) -> Optional[Bean]:
        return next((b for b in self.beans if b.bean_id == bean_id), None) if bean_id else None

    def upsert(self, req: dict[str, Any], now: Optional[datetime] = None) -> Bean:
        """Creates (no id) or updates a bean; only the given fields change. New beans become active."""
        bean = self.get(req.get("id"))
        if bean is None:
            if req.get("id"):
                raise ValueError("Unknown bean")
            if sum(1 for b in self.beans if not b.archived) >= MAX_BEANS:
                raise ValueError(f"At most {MAX_BEANS} beans")
            name = _clean_text(req.get("name"), MAX_NAME)
            if not name:
                raise ValueError("Bean name is required")
            source = self.active
            bean = Bean(
                bean_id=uuid.uuid4().hex[:12],
                name=name,
                # a new bag of the same coffee usually starts from the old recipe
                dose_in_g=source.dose_in_g if source else None,
                grind=source.grind if source else "",
                created_at=(now or datetime.now()).isoformat(timespec="seconds"),
            )
            self.beans.insert(0, bean)
            self.active_id = bean.bean_id
        if "name" in req:
            bean.name = _clean_text(req.get("name"), MAX_NAME) or bean.name
        if "roast_date" in req:
            bean.roast_date = _parse_date(req.get("roast_date"))
        if "dose_in_g" in req:
            bean.dose_in_g = _parse_dose(req.get("dose_in_g"))
        if "grind" in req:
            bean.grind = _clean_text(req.get("grind"), MAX_GRIND)
        if "archived" in req:
            bean.archived = bool(req.get("archived"))
        self._ensure_active()
        self.save()
        return bean

    def select(self, bean_id: Optional[str]) -> Optional[Bean]:
        if bean_id and self.get(bean_id) is None:
            raise ValueError("Unknown bean")
        bean = self.get(bean_id)
        if bean is not None:
            self.active_id = bean.bean_id
            bean.archived = False
        self._ensure_active()
        self.save()
        return self.active

    def record_rating(self, shot: dict[str, Any]) -> None:
        """Keeps the bean's best shot in sync with a (re-)rated shot: balanced + good/unset strength."""
        bean = self.get(shot.get("bean_id"))
        if bean is None:
            return
        dialed = shot.get("taste") == "balanced" and shot.get("strength") in (None, "good")
        if dialed:
            bean.best_shot_id = shot.get("id")
        elif bean.best_shot_id == shot.get("id"):
            bean.best_shot_id = None
        self.save()

    def recipe_snapshot(self) -> dict[str, Any]:
        """Fields copied into a shot when it is recorded."""
        bean = self.active
        if bean is None:
            return {}
        return {
            "bean_id": bean.bean_id,
            "bean_name": bean.name,
            "roast_date": bean.roast_date,
            "dose_in_g": bean.dose_in_g,
            "grind": bean.grind or None,
        }

    def to_status(self, today: Optional[date] = None) -> dict[str, Any]:
        day = today or date.today()
        return {
            "active_id": self.active_id,
            "finer_is_lower": self.finer_is_lower,
            "beans": [b.to_dict(day) for b in self.beans],
        }


# ---- coach ----------------------------------------------------------------------------------


def _check(key: str, label: str, value: str, target: str, state: str, note: str = "") -> dict[str, str]:
    return {"key": key, "label": label, "value": value, "target": target, "state": state, "note": note}


def _fmt_ratio(r: Optional[float]) -> str:
    return f"1:{r:.1f}" if r is not None else "—"


def shot_checks(shot: dict[str, Any], today: date) -> list[dict[str, str]]:
    """Traffic-light checks behind the advice ("ok" / "warn" / "bad" / "unknown")."""
    checks: list[dict[str, str]] = []
    ratio = brew_ratio(shot.get("final_weight_g"), shot.get("dose_in_g"))
    if ratio is None:
        checks.append(_check("ratio", "Ratio", "—", "1:1.5–1:3", "unknown", "Enter the dose in to see the ratio."))
    else:
        lo, hi = RATIO_RANGE
        state = "ok" if lo <= ratio <= hi else "warn"
        note = "" if state == "ok" else ("Very short (ristretto)." if ratio < lo else "Very long (lungo).")
        checks.append(
            _check(
                "ratio", "Ratio", f"{_fmt_ratio(ratio)} ({shot.get('dose_in_g')} g → {float(shot.get('final_weight_g') or 0):.1f} g)",
                "1:1.5–1:3", state, note,
            )
        )
    t = float(shot.get("extraction_time_s") or 0.0)
    lo_t, hi_t = TIME_RANGE_S
    if t < lo_t:
        checks.append(_check("time", "Time", f"{t:.0f} s", "25–35 s", "warn", "Fast: tends to taste sour."))
    elif t > hi_t:
        checks.append(_check("time", "Time", f"{t:.0f} s", "25–35 s", "warn", "Slow: tends to taste bitter."))
    else:
        checks.append(_check("time", "Time", f"{t:.0f} s", "25–35 s", "ok"))
    avg = float(shot.get("avg_flow_gps") or 0.0)
    peak = float(shot.get("peak_flow_gps") or 0.0)
    if shot.get("channeling_detected"):
        checks.append(_check("flow", "Flow", f"{avg:.1f} g/s avg, peak {peak:.1f}", "even", "bad", "Flow spiked: channeling."))
    elif shot.get("dial_in_tag") == "choked":
        checks.append(_check("flow", "Flow", f"{avg:.1f} g/s avg", "even", "bad", "Choked: barely flowed."))
    else:
        checks.append(_check("flow", "Flow", f"{avg:.1f} g/s avg, peak {peak:.1f}", "even", "ok"))
    age = bean_age_days(shot.get("roast_date"), today)
    if age is None:
        checks.append(_check("beans", "Beans", shot.get("bean_name") or "—", "rested 7–30 d", "unknown", "Add a roast date to track freshness."))
    elif age < BEAN_REST_MIN_DAYS:
        checks.append(_check("beans", "Beans", f"{age} d off roast", "rested 7–30 d", "warn", "Very fresh: let them rest a few more days."))
    elif age > BEAN_STALE_DAYS:
        checks.append(_check("beans", "Beans", f"{age} d off roast", "rested 7–30 d", "warn", "Getting old: expect to grind finer."))
    else:
        checks.append(_check("beans", "Beans", f"{age} d off roast", "rested 7–30 d", "ok"))
    taste = shot.get("taste")
    if taste:
        strength = f", {shot['strength']}" if shot.get("strength") else ""
        checks.append(_check("taste", "Taste", f"{taste}{strength}", "balanced", "ok" if taste == "balanced" else "warn"))
    else:
        checks.append(_check("taste", "Taste", "not rated", "balanced", "unknown", "Taste decides: rate the shot."))
    return checks


def shot_changes(shot: dict[str, Any], previous: Optional[dict[str, Any]]) -> list[dict[str, str]]:
    """What differs from the previous shot of the same bean (the one variable you changed)."""
    if not previous:
        return []
    out: list[dict[str, str]] = []

    def _add(label: str, before: Any, after: Any) -> None:
        if before not in (None, "") and after not in (None, "") and str(before) != str(after):
            out.append({"label": label, "before": str(before), "after": str(after)})

    _add("Grind", previous.get("grind"), shot.get("grind"))
    _add("Dose in", f"{previous['dose_in_g']} g" if previous.get("dose_in_g") else None,
         f"{shot['dose_in_g']} g" if shot.get("dose_in_g") else None)
    prev_out = round(float(previous.get("final_weight_g") or 0))
    cur_out = round(float(shot.get("final_weight_g") or 0))
    if abs(prev_out - cur_out) >= 2:
        _add("Yield", f"{prev_out} g", f"{cur_out} g")
    prev_t = round(float(previous.get("extraction_time_s") or 0))
    cur_t = round(float(shot.get("extraction_time_s") or 0))
    if abs(prev_t - cur_t) >= 2:
        _add("Time", f"{prev_t} s", f"{cur_t} s")
    _add("Taste", previous.get("taste"), shot.get("taste"))
    return out


def _bracket(grind: Optional[str], nxt: str, taste: str, older: list[dict[str, Any]]) -> Optional[tuple[str, str]]:
    """If the proposed grind already tasted the opposite way for this bean, return the midpoint."""
    opposite = {"sour": "bitter", "bitter": "sour"}.get(taste)
    if not opposite or grind is None:
        return None
    hit = next((s for s in older if (s.get("grind") or "").strip() == nxt and s.get("taste") == opposite), None)
    if hit is None:
        return None
    try:
        cur, other = float(grind.replace(",", ".")), float(nxt)
    except ValueError:
        return None
    decimals = len(nxt.split(".")[1]) if "." in nxt else 0
    mid = f"{(cur + other) / 2:.{decimals + 1}f}".rstrip("0").rstrip(".")
    if mid in (grind, nxt):
        return None
    return mid, f"Grind {nxt} tasted {opposite} before, {grind} tastes {taste}: try in between."


def advise(
    shot: dict[str, Any],
    previous: Optional[dict[str, Any]] = None,
    finer_is_lower: bool = True,
    today: Optional[date] = None,
    older: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """One next step for this bean, plus the checks and changes that explain it.

    ``older`` are earlier shots of the same bean (newest first); they let the coach bracket the grind
    instead of bouncing between two settings that were already too sour and too bitter.
    """
    day = today or date.today()
    taste = shot.get("taste")
    strength = shot.get("strength")
    tag = shot.get("dial_in_tag")
    t = float(shot.get("extraction_time_s") or 0.0)
    out_g = float(shot.get("final_weight_g") or 0.0)
    dose = shot.get("dose_in_g")
    grind = shot.get("grind")
    ratio = brew_ratio(out_g, dose)
    keep = []
    if dose:
        keep.append(f"{dose} g in")
    keep.append(f"{round(out_g)} g out")
    keep_txt = "Keep " + " → ".join(keep) + "."

    def grind_action(finer: bool, steps: int = 1, why: str = "") -> dict[str, Any]:
        nxt = step_grind(grind, finer, finer_is_lower, steps)
        word = "finer" if finer else "coarser"
        amount = f"{steps} steps " if steps > 1 else ""
        label = f"Grind {amount}{word}"
        bracket = _bracket(grind, nxt, taste or "", older or []) if nxt is not None else None
        if bracket is not None:
            nxt, why = bracket[0], bracket[1]
            label = f"Grind a little {word}"
        if nxt is not None:
            label += f" · {grind} → {nxt}"
        return {
            "kind": "grind",
            "label": label,
            "detail": f"{why} {keep_txt}".strip(),
            "apply": {"grind": nxt} if nxt is not None else None,
        }

    def yield_action(longer: bool, why: str) -> dict[str, Any]:
        target = round(out_g + (YIELD_STEP_G if longer else -YIELD_STEP_G))
        new_ratio = f" (1:{target / float(dose):.1f})" if dose else ""
        return {
            "kind": "yield",
            "label": f"{'Longer' if longer else 'Shorter'} shot · {round(out_g)} → {target} g{new_ratio}",
            "detail": f"{why} Set the Dose on the Linea Mini to {target} g; keep the grind.",
            "apply": None,
        }

    if tag == "choked":
        action = grind_action(False, 2, "The shot barely flowed.")
        status = "adjust"
    elif shot.get("channeling_detected"):
        action = {
            "kind": "prep",
            "label": "Fix the puck prep first",
            "detail": "The flow spiked mid-shot (channeling). Stir the grounds (WDT), tamp level, and pull the "
            "same recipe again before changing the grind.",
            "apply": None,
        }
        status = "adjust"
    elif not taste:
        action = {
            "kind": "taste",
            "label": "Taste it, then rate it",
            "detail": "Taste decides the next change. " + (shot.get("dial_in_hint") or ""),
            "apply": None,
        }
        status = "needs_taste"
    elif taste == "sour":
        fast = t < TIME_RANGE_S[0] or tag == "fast"
        if fast or ratio is None or ratio >= 2.3:
            action = grind_action(True, 1, f"Sour{' and fast' if fast else ''}: under-extracted.")
        else:
            action = yield_action(True, f"Sour at a short ratio ({_fmt_ratio(ratio)}): let it run longer.")
        status = "adjust"
    elif taste == "bitter":
        slow = t > TIME_RANGE_S[1] or tag == "slow"
        if slow or ratio is None or ratio <= 1.8:
            action = grind_action(False, 1, f"Bitter{' and slow' if slow else ''}: over-extracted.")
        else:
            action = yield_action(False, f"Bitter at a long ratio ({_fmt_ratio(ratio)}): stop it earlier.")
        status = "adjust"
    elif strength == "weak":
        action = yield_action(False, "Balanced but weak: a lower ratio makes it stronger.")
        status = "adjust"
    elif strength == "strong":
        action = yield_action(True, "Balanced but too intense: a higher ratio opens it up.")
        status = "adjust"
    else:
        action = {
            "kind": "keep",
            "label": "Dialed in · keep this recipe",
            "detail": "Balanced. Saved as this bean's best shot; repeat it.",
            "apply": None,
        }
        status = "dialed"

    return {
        "status": status,
        "action": action,
        "ratio": ratio,
        "checks": shot_checks(shot, day),
        "changes": shot_changes(shot, previous),
        "principle": "Change one thing per shot. Taste decides: sour → finer or longer, bitter → coarser or "
        "shorter; the ratio sets the strength.",
    }


def decorate_history(
    shots: list[dict[str, Any]],
    finer_is_lower: bool = True,
    today: Optional[date] = None,
) -> list[dict[str, Any]]:
    """Adds ratio + advice to each shot (newest first), comparing only with the same bean's shots."""
    out: list[dict[str, Any]] = []
    for idx, shot in enumerate(shots):
        bean_id = shot.get("bean_id")
        older = [s for s in shots[idx + 1:] if bean_id and s.get("bean_id") == bean_id]
        item = dict(shot)
        item["ratio"] = brew_ratio(shot.get("final_weight_g"), shot.get("dose_in_g"))
        item["advice"] = advise(
            shot, older[0] if older else None, finer_is_lower=finer_is_lower, today=today, older=older
        )
        out.append(item)
    return out
