"""Dial-in log: bean library, recipe snapshots, taste rating, and the taste-first coach."""

from __future__ import annotations

import asyncio
import inspect
import json
from datetime import date, datetime, timezone
from typing import Any, Optional

import pytest

from brewbyproxy import dial_in, main, web_server
from brewbyproxy.dial_in import DEFAULT_BEAN_NAME, BeanLibrary, advise, brew_ratio, decorate_history, step_grind
from brewbyproxy.shot_tracker import ShotRecord, ShotTracker, render_shots_csv

TODAY = date(2026, 12, 26)


def shot(
    sid: str = "s1",
    out: float = 36.0,
    t: float = 28.0,
    dose: Optional[float] = 18.0,
    grind: Optional[str] = "14",
    taste: Optional[str] = None,
    strength: Optional[str] = None,
    tag: str = "balanced",
    bean: Optional[str] = "b1",
    **extra: Any,
) -> dict[str, Any]:
    base = {
        "id": sid, "started_at": f"2026-12-26T08:{sid[-1]}0:00Z", "final_weight_g": out, "extraction_time_s": t,
        "avg_flow_gps": round(out / t, 2), "peak_flow_gps": 2.0, "dial_in_tag": tag, "dial_in_label": tag.title(),
        "dial_in_hint": "", "channeling_detected": False, "dose_in_g": dose, "grind": grind, "taste": taste,
        "strength": strength, "bean_id": bean, "bean_name": "Guji" if bean else None, "roast_date": "2026-12-14",
    }
    base.update(extra)
    return base


# ---- helpers ----------------------------------------------------------------------------------


def test_ratio_and_grind_steps() -> None:
    assert brew_ratio(36.4, 18.0) == 2.02
    assert brew_ratio(36.0, None) is None and brew_ratio(36.0, 0) is None
    assert step_grind("14", finer=True) == "13"
    assert step_grind("14", finer=False) == "15"
    assert step_grind("2.5", finer=True) == "2.4"
    assert step_grind("14", finer=True, finer_is_lower=False) == "15"  # grinders where higher = finer
    assert step_grind("14", finer=False, steps=2) == "16"
    assert step_grind("3B", finer=True) is None  # non-numeric dials: advice without a number


# ---- bean library -----------------------------------------------------------------------------


def test_bean_library_create_select_archive_and_persist(tmp_path) -> None:
    path = tmp_path / "beans.json"
    lib = BeanLibrary.load(path)
    guji = lib.upsert({"name": "  Ethiopia   Guji ", "roast_date": "2026-12-14", "dose_in_g": "18", "grind": "14"})
    assert (guji.name, guji.dose_in_g, guji.grind, lib.active_id) == ("Ethiopia Guji", 18.0, "14", guji.bean_id)
    # a new bag starts from the active recipe and becomes active
    brazil = lib.upsert({"name": "Brazil"})
    assert (brazil.dose_in_g, brazil.grind, lib.active_id) == (18.0, "14", brazil.bean_id)
    lib.upsert({"id": brazil.bean_id, "grind": "16"})
    assert lib.recipe_snapshot() == {
        "bean_id": brazil.bean_id, "bean_name": "Brazil", "roast_date": None, "dose_in_g": 18.0, "grind": "16",
    }
    lib.select(guji.bean_id)
    assert lib.recipe_snapshot()["grind"] == "14"  # switching beans switches the recipe
    lib.upsert({"id": guji.bean_id, "archived": True})
    assert lib.active_id == brazil.bean_id  # finishing the active bag falls back to an open bean
    lib.finer_is_lower = False
    lib.save()

    again = BeanLibrary.load(path)
    assert [b.name for b in again.beans] == ["Brazil", "Ethiopia Guji", "House beans"]
    assert again.get(guji.bean_id).archived and again.finer_is_lower is False
    status = again.to_status(TODAY)
    assert status["beans"][1]["age_days"] == 12


def test_everyone_starts_with_house_beans(tmp_path) -> None:
    """No setup needed: the default bean is active from the start, so shots always share one bean."""
    path = tmp_path / "beans.json"
    lib = BeanLibrary.load(path)
    house = lib.active
    assert house is not None and house.name == DEFAULT_BEAN_NAME and path.exists()
    assert lib.recipe_snapshot()["bean_id"] == house.bean_id
    assert BeanLibrary.load(path).active_id == house.bean_id  # created once, not on every start
    lib.upsert({"id": house.bean_id, "dose_in_g": "18", "grind": "12"})
    lib.upsert({"id": house.bean_id, "archived": True})  # last open bag finished
    fresh = lib.active
    assert fresh.bean_id != house.bean_id and (fresh.name, fresh.dose_in_g, fresh.grind) == (DEFAULT_BEAN_NAME, 18.0, "12")
    lib.select(None)
    assert lib.active_id == fresh.bean_id  # never "no beans"
    assert BeanLibrary.load(None).active.name == DEFAULT_BEAN_NAME


@pytest.mark.parametrize(
    "req, msg",
    [
        ({}, "name is required"),
        ({"name": "X", "dose_in_g": "4"}, "between 5 and 30"),
        ({"name": "X", "dose_in_g": "abc"}, "must be a number"),
        ({"name": "X", "roast_date": "14.12.2026"}, "YYYY-MM-DD"),
        ({"id": "nope", "grind": "1"}, "Unknown bean"),
    ],
)
def test_bean_library_rejects_bad_input(tmp_path, req, msg) -> None:
    with pytest.raises(ValueError, match=msg):
        BeanLibrary.load(tmp_path / "beans.json").upsert(req)


# ---- shot tracker -----------------------------------------------------------------------------


def _record(**kw: Any) -> ShotRecord:
    base = dict(
        shot_id="2026-12-26T08:00:00Z", started_at="2026-12-26T08:00:00Z", final_weight_g=36.0, valve_cut_g=35.0,
        drip_tail_g=1.0, first_drop_s=5.0, valve_time_s=33.0, extraction_time_s=28.0, avg_flow_gps=1.3,
        peak_flow_gps=1.8, dial_in_tag="balanced", dial_in_label="Balanced", dial_in_hint="", channeling_detected=False,
    )
    base.update(kw)
    return ShotRecord(**base)


def test_shot_record_round_trips_recipe_and_rating_and_old_files_still_load() -> None:
    rec = _record(bean_id="b1", bean_name="Guji", dose_in_g=18.0, grind="14", taste="sour", strength="weak")
    again = ShotRecord.from_dict(rec.to_dict())
    assert (again.bean_id, again.dose_in_g, again.grind, again.taste, again.strength) == ("b1", 18.0, "14", "sour", "weak")
    legacy = rec.to_dict()
    for key in ("bean_id", "bean_name", "roast_date", "dose_in_g", "grind", "taste", "strength"):
        legacy.pop(key)
    assert ShotRecord.from_dict(legacy).taste is None
    bogus = dict(rec.to_dict(), taste="delicious")
    assert ShotRecord.from_dict(bogus).taste is None
    assert render_shots_csv([rec.to_summary_dict()]).splitlines()[0].endswith(
        "bean_name,roast_date,dose_in_g,grind,taste,strength"
    )


def test_tracker_update_shot_validates_and_persists(tmp_path) -> None:
    tracker = ShotTracker(shots_file=tmp_path / "shots.json")
    tracker._history.insert(0, _record())
    tracker.update_shot("2026-12-26T08:00:00Z", {"taste": "bitter", "strength": "strong", "grind": "15", "dose_in_g": "18.5"})
    reloaded = ShotTracker(shots_file=tmp_path / "shots.json").get_summaries()[0]
    assert (reloaded["taste"], reloaded["strength"], reloaded["grind"], reloaded["dose_in_g"]) == ("bitter", "strong", "15", 18.5)
    tracker.update_shot("2026-12-26T08:00:00Z", {"taste": None})
    assert tracker.get_summaries()[0]["strength"] is None  # clearing the taste clears strength
    with pytest.raises(ValueError, match="taste must be"):
        tracker.update_shot("2026-12-26T08:00:00Z", {"taste": "yummy"})
    with pytest.raises(ValueError, match="Unknown shot"):
        tracker.update_shot("nope", {"taste": "sour"})


def test_tracker_snapshots_the_active_recipe_into_new_shots(tmp_path) -> None:
    now = [0.0]
    tracker = ShotTracker(clock=lambda: now[0], wall_clock=lambda: datetime(2026, 12, 26, tzinfo=timezone.utc))
    lib = BeanLibrary.load(tmp_path / "beans.json")
    lib.upsert({"name": "Guji", "dose_in_g": 18, "grind": "14"})
    tracker.recipe_provider = lib.recipe_snapshot
    tracker.on_valve_open(first_drop_threshold_g=0.3, target_dose_g=36.0)
    for i in range(1, 300):
        now[0] = i * 0.1
        tracker.on_sample(max(0.0, (i - 50) * 0.15), 1.5 if i > 50 else 0.0)
    tracker.on_valve_close()
    now[0] += 10.0
    rec = tracker.tick()
    assert rec is not None and (rec.bean_name, rec.dose_in_g, rec.grind) == ("Guji", 18.0, "14")


# ---- coach ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kw, kind, label",
    [
        ({}, "taste", "Taste it"),
        ({"taste": "sour", "t": 21.0, "tag": "fast"}, "grind", "Grind finer · 14 → 13"),
        ({"taste": "sour", "out": 32.0}, "yield", "Longer shot · 32 → 35 g"),
        ({"taste": "bitter", "t": 38.0, "tag": "slow"}, "grind", "Grind coarser · 14 → 15"),
        ({"taste": "bitter", "out": 45.0}, "yield", "Shorter shot · 45 → 42 g"),
        ({"taste": "balanced", "strength": "weak"}, "yield", "Shorter shot"),
        ({"taste": "balanced", "strength": "strong"}, "yield", "Longer shot"),
        ({"taste": "balanced"}, "keep", "Dialed in"),
        ({"taste": "balanced", "channeling_detected": True}, "prep", "puck prep"),
        ({"taste": "sour", "tag": "choked", "t": 50.0}, "grind", "Grind 2 steps coarser · 14 → 16"),
    ],
)
def test_coach_picks_one_next_step(kw, kind, label) -> None:
    adv = advise(shot(**kw), today=TODAY)
    assert adv["action"]["kind"] == kind
    assert label in adv["action"]["label"]


def test_coach_offers_the_grind_to_apply_and_respects_grinder_direction() -> None:
    adv = advise(shot(taste="sour", t=21.0, tag="fast"), today=TODAY)
    assert adv["action"]["apply"] == {"grind": "13"}
    assert "Keep 18.0 g in → 36 g out." in adv["action"]["detail"]
    reverse = advise(shot(taste="sour", t=21.0, tag="fast"), finer_is_lower=False, today=TODAY)
    assert reverse["action"]["apply"] == {"grind": "15"}
    no_number = advise(shot(taste="sour", t=21.0, tag="fast", grind="3B"), today=TODAY)
    assert no_number["action"]["label"] == "Grind finer" and no_number["action"]["apply"] is None


def test_coach_brackets_instead_of_bouncing_between_two_settings() -> None:
    shots = [
        shot("s3", grind="14", taste="sour", t=22.0, tag="fast"),
        shot("s2", grind="13", taste="bitter", t=36.0, tag="slow"),
    ]
    adv = decorate_history(shots, today=TODAY)[0]["advice"]
    assert adv["action"]["apply"] == {"grind": "13.5"}
    assert "Grind 13 tasted bitter before, 14 tastes sour" in adv["action"]["detail"]


def test_checks_and_changes_explain_the_advice() -> None:
    adv = advise(
        shot(taste="sour", t=21.0, tag="fast", roast_date="2026-12-24"),
        previous=shot("s0", grind="15", taste="sour", t=19.0),
        today=TODAY,
    )
    checks = {c["key"]: c for c in adv["checks"]}
    assert checks["ratio"]["value"].startswith("1:2.0") and checks["ratio"]["state"] == "ok"
    assert checks["time"]["state"] == "warn" and "sour" in checks["time"]["note"]
    assert checks["beans"]["state"] == "warn" and "rest" in checks["beans"]["note"]  # 2 days off roast
    assert checks["taste"]["value"] == "sour"
    assert {"label": "Grind", "before": "15", "after": "14"} in adv["changes"]
    unknown = {c["key"]: c for c in advise(shot(dose=None, roast_date=None), today=TODAY)["checks"]}
    assert unknown["ratio"]["state"] == "unknown" and unknown["beans"]["state"] == "unknown"


def test_history_compares_only_shots_of_the_same_bean() -> None:
    shots = [
        shot("s3", bean="b1", grind="14"),
        shot("s2", bean="b2", grind="20"),  # other beans in between are ignored
        shot("s1", bean="b1", grind="15"),
    ]
    out = decorate_history(shots, today=TODAY)
    assert out[0]["advice"]["changes"] == [{"label": "Grind", "before": "15", "after": "14"}]
    assert out[1]["advice"]["changes"] == []
    assert out[0]["ratio"] == 2.0


# ---- portal API & wiring ----------------------------------------------------------------------


def _server(handler) -> web_server.WebPortalServer:
    async def _noop(*_a, **_kw):
        return True

    cb = web_server.PortalCallbacks(
        get_status=lambda: {"bookoo": {}, "mini": {}, "logs": []},
        scan_bookoo=lambda: asyncio.sleep(0, result=[]),
        bind_bookoo=_noop,
        forget_bookoo=_noop,
        tare_bookoo=_noop,
        set_advertise_name=_noop,
        set_keepalive_when_off=_noop,
        start_pairing=lambda: asyncio.sleep(0, result=180),
        stop_pairing=_noop,
        clear_logs=lambda: None,
        get_dial_in=lambda: {"active_id": None, "finer_is_lower": True, "beans": []},
        dial_in=handler,
    )
    return web_server.WebPortalServer(callbacks=cb, host="127.0.0.1", port=0)


async def test_dial_in_endpoints_route_actions_and_map_errors_to_400() -> None:
    seen: list[tuple[str, dict]] = []

    async def handler(action: str, req: dict) -> dict:
        seen.append((action, req))
        if req.get("taste") == "yummy":
            raise ValueError("taste must be one of sour, balanced, bitter")
        return {"ok": True}

    srv = _server(handler)
    st, _, raw = await srv._dispatch("GET", "/api/dialin", b"")
    assert st == "200 OK" and json.loads(raw)["beans"] == []
    st, _, _ = await srv._dispatch("POST", "/api/dialin/rate", json.dumps({"id": "s1", "taste": "sour"}).encode())
    assert st == "200 OK" and seen == [("rate", {"id": "s1", "taste": "sour"})]
    st, _, raw = await srv._dispatch("POST", "/api/dialin/rate", json.dumps({"id": "s1", "taste": "yummy"}).encode())
    assert st == "400 Bad Request" and "taste must be" in json.loads(raw)["error"]
    st, _, _ = await srv._dispatch("POST", "/api/dialin/drop-table", b"{}")
    assert st == "404 Not Found"


def test_daemon_wires_bean_library_into_shots_status_and_portal() -> None:
    src = inspect.getsource(main.run_daemon)
    assert 'dial_in.BeanLibrary.load(state_file.parent / "beans.json")' in src
    assert "shot_tracker.recipe_provider = beans.recipe_snapshot" in src
    assert '"dial_in": _dial_in_status()' in src and "get_shots=_decorated_shots" in src
    html = web_server.PORTAL_HTML
    for el_id in ("beanChip", "beanList", "beanEditView", "coach", "tasteAsk", "coachApply", "coachStrength"):
        assert f'id="{el_id}"' in html
    # beans and the "why" details live in native bottom sheets; bean + taste sit in the card header,
    # the taste panel starts closed
    assert '<dialog class="sheet" id="beanSheet"' in html and '<dialog class="sheet" id="coachWhy"' in html
    assert 'id="coach" hidden' in html and 'id="tasteAsk" hidden' in html and 'id="coachNext" hidden' in html
    hdr = html[html.index('<div class="shot-hdr">'):html.index('<div class="taste-panel"')]
    assert 'id="beanChip"' in hdr and 'id="tasteAsk"' in hdr and 'id="shotBadge"' in hdr
    assert "[hidden] { display: none !important; }" in html  # flex rows must still hide
    # phones: no sideways scrolling, no iOS focus zoom (fields >= 16px)
    css = (web_server._STATIC_DIR / "portal.css").read_text(encoding="utf-8")
    assert "html, body { overflow-x: clip; }" in css
    assert "select, textarea { font-size: 16px !important; }" in css
    js = (web_server._STATIC_DIR / "portal_dialin.js").read_text(encoding="utf-8")
    assert "localStorage.getItem('bridge.coachOn') !== '0'" in js  # the coach can be switched off
    assert "portal_dialin.js" in web_server._PORTAL_JS_PARTS
    assert "syncDialInStatus(d);" in html and "syncCoach(shot);" in html


def test_rating_keeps_the_beans_best_shot_in_sync(tmp_path) -> None:
    lib = BeanLibrary.load(tmp_path / "beans.json")
    bean = lib.upsert({"name": "Guji"})
    lib.record_rating({"id": "s1", "bean_id": bean.bean_id, "taste": "balanced", "strength": None})
    assert bean.best_shot_id == "s1"
    lib.record_rating({"id": "s1", "bean_id": bean.bean_id, "taste": "balanced", "strength": "weak"})
    assert bean.best_shot_id is None  # re-rated: no longer the best
    lib.record_rating({"id": "s2", "bean_id": bean.bean_id, "taste": "balanced", "strength": "good"})
    lib.record_rating({"id": "s3", "bean_id": None, "taste": "balanced"})  # shot without beans: ignored
    assert BeanLibrary.load(tmp_path / "beans.json").get(bean.bean_id).best_shot_id == "s2"
    assert "beans.record_rating(shot_tracker.update_shot(shot_id, patch))" in inspect.getsource(main.run_daemon)
