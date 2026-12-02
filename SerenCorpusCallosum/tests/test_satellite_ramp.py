"""
The room satellites get grows with the page (1 Dec 2026).

satellite_share makes room for a core's episodes by taking it from the lowest
rows, and a small page has no rows to spare. Measured on two sets at four page
sizes, a quarter of the page cost answers at 250 tokens on both, split them at
500 (one gained three questions of 57, the other lost four to eight of 476),
and won on both from 1,000 up; a tenth at 500 lost on neither. So the share is
a line, not a number: none at or under satellite_share_from tokens, all of it
at or over satellite_share_full, straight between. Pinned here:

- the line itself, its ends, and what a line drawn backwards means
- a page at or under the start is packed exactly as at share 0
- a page at or over the end is packed exactly as with the plain share
- between the two a page gets part of the room
- 0 and 0 is the whole share at every size, and the two are live knobs
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import test_satellite_room as room  # noqa: E402
from seren_corpus_callosum.config import FederationConfig, share_for_page  # noqa: E402
from seren_corpus_callosum.fusion import packet_cost  # noqa: E402


def _ids(fused):
    return [f.hit.id for f in fused]


def test_the_line():
    assert share_for_page(0.25, 250, 250, 1000) == 0.0, "at the start: none"
    assert share_for_page(0.25, 100, 250, 1000) == 0.0
    assert abs(share_for_page(0.25, 500, 250, 1000) - 0.25 / 3) < 1e-9, "a third of the way: a third of it"
    assert abs(share_for_page(0.25, 625, 250, 1000) - 0.125) < 1e-9, "half way: half of it"
    assert share_for_page(0.25, 1000, 250, 1000) == 0.25 and share_for_page(0.25, 8000, 250, 1000) == 0.25
    assert share_for_page(0.0, 4000, 250, 1000) == 0.0, "no share, no room, whatever the page"


def test_neither_set_is_the_whole_share_at_every_size():
    for budget in (60, 250, 500, 4000):
        assert share_for_page(0.25, budget) == 0.25 == share_for_page(0.25, budget, 0, 0)
    assert share_for_page(0.25, 800, 0, 1000) == 0.2, "an end with no start: the line runs from nothing"


def test_a_line_drawn_backwards_is_a_step_at_the_start():
    for full in (0, 300, 500):
        assert share_for_page(0.25, 500, 500, full) == 0.0 and share_for_page(0.25, 501, 500, full) == 0.25, full


def test_a_page_at_or_under_the_start_is_packed_as_at_share_zero():
    mem = room._cores(sats={0: 2, 1: 2, 2: 2})
    for budget in (room.EIGHT, room.EIGHT // 2):
        plain = room._search(mem, budget)
        ramped = room._search(mem, budget, satellite_share=0.3, satellite_share_from=room.EIGHT, satellite_share_full=4000)
        assert _ids(ramped) == _ids(plain), "the same rows and the same edges, in the same order"
    assert room._edges(room._search(mem, room.EIGHT, satellite_share=0.3)), "which the plain share would have changed"


def test_a_page_at_or_over_the_end_is_packed_as_with_the_plain_share():
    mem = room._cores(sats={0: 2, 1: 2, 2: 2})
    for budget in (1000, 4000):
        plain = room._search(mem, budget, satellite_share=0.25)
        ramped = room._search(mem, budget, satellite_share=0.25, satellite_share_from=250, satellite_share_full=1000)
        assert _ids(ramped) == _ids(plain)


def test_between_the_two_a_page_gets_part_of_the_room():
    mem = room._cores(sats={0: 2})
    whole = room._search(mem, room.EIGHT, satellite_share=0.3)                    # 28 of 96 tokens: two episodes of 13
    half = room._search(mem, room.EIGHT, satellite_share=0.3, satellite_share_full=room.EIGHT * 2)   # 14: one
    assert [e.id for e in room._edges(whole)] == ["s00.0", "s00.1"]
    assert [e.id for e in room._edges(half)] == ["s00.0"], "half the room, the first episode only"
    assert len(room._rows(half)) >= len(room._rows(whole)) and packet_cost(half) <= room.EIGHT


def test_a_search_cut_at_rows_is_untouched_by_the_line():
    mem = room._cores(sats={0: 2, 1: 2, 2: 2})
    plain = room._search(mem, None)
    ramped = room._search(mem, None, satellite_share=0.25, satellite_share_from=250, satellite_share_full=1000)
    assert _ids(ramped) == _ids(plain), "no page, no share: the count, as ever"


def test_they_load_and_they_are_live_knobs(tmp_path):
    cfg = FederationConfig.from_dict({"satellite_share_from": -5, "satellite_share_full": "1000"})
    assert (cfg.satellite_share_from, cfg.satellite_share_full) == (0, 1000)
    from fastapi.testclient import TestClient
    from seren_corpus_callosum.app import create_app
    from seren_corpus_callosum.config import (_DEFAULT_SATELLITE_SHARE_FROM, _DEFAULT_SATELLITE_SHARE_FULL, load_config)
    app = create_app(load_config(str(tmp_path / "nope.yaml")))
    app.state.transport = room.Canned(room._cores())
    with TestClient(app) as c:
        by = {r["key"]: r for r in c.get("/knobs").json()["federation"]}
        for key, default in (("satellite_share_from", _DEFAULT_SATELLITE_SHARE_FROM),
                             ("satellite_share_full", _DEFAULT_SATELLITE_SHARE_FULL)):
            assert by[key]["default"] == default and by[key]["runtime_settable"] is True and by[key]["what"], key
        r = c.post("/configure", json={"satellite_share_from": 300, "satellite_share_full": 1200})
        assert r.status_code == 200 and r.json()["changed"] == {"satellite_share_from": 300, "satellite_share_full": 1200}
        st = c.get("/stores").json()
        assert st["satellite_share_from"] == 300 and st["satellite_share_full"] == 1200
        assert {"satellite_share_from", "satellite_share_full"} <= set(st["supported_knobs"])


# ── what ships ───────────────────────────────────────────────────────────────

def test_what_ships():
    cfg = FederationConfig()
    assert (cfg.satellite_share, cfg.satellite_share_from, cfg.satellite_share_full) == (0.25, 250, 750)
    assert (cfg.satellite_top, cfg.satellites_per_core, cfg.satellite_order, cfg.satellite_budget) == (5, 5, "recent", 3)
    assert FederationConfig.from_dict({}).satellite_share_full == 750, "and a config that says nothing loads the same"
    # an eighth of a 500-token page, the whole quarter from 750 up, nothing at 250
    line = [share_for_page(cfg.satellite_share, b, cfg.satellite_share_from, cfg.satellite_share_full)
            for b in (250, 500, 750, 4000)]
    assert line == [0.0, 0.125, 0.25, 0.25]


def test_as_shipped_memory_is_asked_for_five_a_core_and_a_small_page_is_left_alone():
    import asyncio
    from seren_corpus_callosum.config import StoreConfig
    from seren_corpus_callosum.federation import Federation
    mem = room._cores(sats={0: 2, 1: 2, 2: 2})

    def shipped(budget, **ov):
        t = room.Canned(mem)
        cfg = FederationConfig(stores=[StoreConfig(name="mem", type="seren_memory", url="http://mem")],
                               n_results=10, fetch_multiplier=2, edges_enabled=False, **ov)
        return asyncio.run(Federation(cfg, t).search("q", budget_tokens=budget)), t

    fused, t = shipped(None)
    assert t.calls[0][1]["surroundings_n"] == 5, "five a core, asked for by name"
    assert [e.id for e in room._edges(fused)] == ["s00.0", "s01.0", "s02.0"], "cut at rows: the count, round-robin, as ever"
    small, _ = shipped(room.EIGHT)                                        # 96 tokens: far under the 250 the line starts at
    assert _ids(small) == _ids(shipped(room.EIGHT, satellite_share=0.0)[0]), "packed as at share 0"
    big, _ = shipped(4000)
    assert len(room._edges(big)) == 6, "a page past the line: every episode of the top cores has room"
