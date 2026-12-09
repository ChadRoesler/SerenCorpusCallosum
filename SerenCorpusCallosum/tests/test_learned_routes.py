"""
A Callosum can hand on what it has learned (8 Dec 2026).

A habit (each store's recent best-hit distances) and the names tally are
learned from the questions a Callosum is asked. A copy of an install, stood up
to try a setting on, starts with neither, so it was tested cold and then judged
by a habit learned from the test's own questions. GET /learned says what one
has learned; POST /learned takes it. Pinned here:

- a new Callosum has learned nothing, and says so
- what is read back is what was taken: the distances, each store's kind and
  embedder, the tally's rows
- a taken habit is a habit: the store is warm and its usual is the median
- taking replaces what was there, unless told to add
- a store this Callosum does not have is skipped, and so is a habit learned
  under another embedder, each with the reason
- what is taken is kept across a restart
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from seren_corpus_callosum.app import create_app
from seren_corpus_callosum.config import load_config

YAML = """
federation:
  stores:
    - {name: mem, type: seren_memory, url: "http://127.0.0.1:9"}
    - {name: loci, type: seren_loci, url: "http://127.0.0.1:9"}
"""
BESTS = [0.30 + 0.01 * i for i in range(25)]


def _app(tmp_path, state="learned.json"):
    cfg_file = tmp_path / "seren-corpus-callosum.yaml"
    cfg_file.write_text(YAML + (f'state_path: "{(tmp_path / state).as_posix()}"\n' if state else "state_path: off\n"), encoding="utf-8")
    return create_app(load_config(str(cfg_file)))


def test_a_new_callosum_has_learned_nothing(tmp_path):
    with TestClient(_app(tmp_path)) as c:
        got = c.get("/learned").json()
        assert got["fit"] == {} and got["names"] == {"rows": []} and got["shape"] == 1


def test_what_is_read_back_is_what_was_taken_and_a_taken_habit_is_a_habit(tmp_path):
    with TestClient(_app(tmp_path)) as c:
        r = c.post("/learned", json={"fit": {"mem": {"bests": BESTS}}, "names": {"rows": [["kitchen", "seren"], ["garden"]]}})
        assert r.status_code == 200, r.text
        assert r.json()["loaded"]["mem"]["asked"] == 25 and r.json()["loaded"]["mem"]["warm"] is True
        assert r.json()["names_rows"] == 2 and r.json()["skipped"] == {}
        got = c.get("/learned").json()
        assert got["fit"]["mem"]["bests"] == BESTS and got["fit"]["mem"]["type"] == "seren_memory"
        assert got["fit"]["mem"]["usual"] == round(sorted(BESTS)[12], 4), "the usual best is the median of what it was handed"
        assert got["names"]["rows"] == [["kitchen", "seren"], ["garden"]]
        assert c.get("/stores").json()["fit"]["mem"]["asked"] == 25, "and it is the habit the Callosum searches by"


def test_taking_replaces_what_was_there_unless_told_to_add(tmp_path):
    with TestClient(_app(tmp_path)) as c:
        c.post("/learned", json={"fit": {"mem": {"bests": BESTS}}, "names": {"rows": [["kitchen"]]}})
        r = c.post("/learned", json={"fit": {"mem": {"bests": [0.5] * 5}}, "names": {"rows": [["garden"]]}})
        assert r.json()["loaded"]["mem"]["asked"] == 5 and r.json()["replaced"] is True
        assert c.get("/learned").json()["names"]["rows"] == [["garden"]]
        r = c.post("/learned", json={"fit": {"mem": {"bests": [0.6] * 3}}, "replace": False})
        assert r.json()["loaded"]["mem"]["asked"] == 8 and r.json()["names_rows"] is None
        assert c.get("/learned").json()["names"]["rows"] == [["garden"]], "a tally nobody sent is left alone"


def test_a_store_it_does_not_have_and_another_embedder_are_skipped_with_the_reason(tmp_path):
    app = _app(tmp_path)
    with TestClient(app) as c:
        app.state.learned.embedders["mem"] = "model-a"
        r = c.post("/learned", json={"fit": {"elsewhere": {"bests": BESTS}, "mem": {"bests": BESTS, "embedder": "model-b"},
                                             "loci": {"bests": BESTS, "embedder": "anything"}}}).json()
        assert "no store by that name" in r["skipped"]["elsewhere"]
        assert "model-b" in r["skipped"]["mem"] and "model-a" in r["skipped"]["mem"] and "units" in r["skipped"]["mem"]
        assert r["loaded"]["loci"]["asked"] == 25, "this Callosum knows no embedder for loci yet: nothing to compare, so it is taken"
        assert "mem" not in c.get("/learned").json()["fit"]
        ok = c.post("/learned", json={"fit": {"mem": {"bests": BESTS, "embedder": "model-a"}}}).json()
        assert ok["loaded"]["mem"]["asked"] == 25, "the same embedder: taken"
        app.state.learned.embedders["loci"] = "/opt/seren-models/all-MiniLM-L6-v2"
        r = c.post("/learned", json={"fit": {"loci": {"bests": BESTS[:5], "embedder": "sentence-transformers/all-MiniLM-L6-v2"}}}).json()
        assert r["loaded"]["loci"]["asked"] == 5 and r["skipped"] == {},             "one model, named by its hub name in the house and by a folder in the copy: the same embedder"


def test_what_is_taken_is_kept_across_a_restart(tmp_path):
    with TestClient(_app(tmp_path)) as c:
        c.post("/learned", json={"fit": {"mem": {"bests": BESTS}}, "names": {"rows": [["kitchen"]]}})
    with TestClient(_app(tmp_path)) as c:
        got = c.get("/learned").json()
        assert got["fit"]["mem"]["bests"] == BESTS and got["names"]["rows"] == [["kitchen"]]


# -- learns: false freezes what was learned (8 Dec 2026) --------------------------------------
# A run of two hundred questions nearly refills the habit's window, so the last question of a
# run was judged by another habit than the first, and the second setting of a sweep by a habit
# the first one shaped. Frozen, every question is judged the same.

class _Canned:
    async def post_json(self, url, payload, headers=None):
        if url.endswith("/by_topic") or url.endswith("/by_name"):
            return {"hits": []}
        if url.startswith("http://mem"):
            return {"hits": [{"tier": "long", "content": "an episode", "topic": "kitchen", "score": 0.9, "raw_distance": 0.4,
                              "id": "m0", "metadata": {"kind": "core"}}], "searched_tiers": ["long"]}
        return {"finder": "hybrid", "hits": [{"id": "f0", "project": "home", "key": "kettle", "value": "v", "why": None,
                                              "score": 0.9, "match_kind": "hybrid", "raw_distance": 0.9}]}


def _fed(fit, **ov):
    from seren_corpus_callosum.config import FederationConfig, StoreConfig
    from seren_corpus_callosum.federation import Federation
    cfg = FederationConfig(stores=[StoreConfig(name="mem", type="seren_memory", url="http://mem"),
                                   StoreConfig(name="loci", type="seren_loci", url="http://loci")],
                           satellite_edges_enabled=False, citation_edges_enabled=False, **ov)
    return Federation(cfg, _Canned(), fit=fit)


def test_a_frozen_callosum_learns_nothing_from_the_questions_it_is_asked():
    import asyncio
    from seren_corpus_callosum.config import FederationConfig
    from seren_corpus_callosum.fit import FitTracker
    assert FederationConfig().learns is True and FederationConfig.from_dict({"learns": False}).learns is False
    handed = FitTracker(warm=3)
    for d in (0.5, 0.55, 0.6):
        handed.note("mem", d)
    frozen = _fed(handed, learns=False)
    for q in ("where is the kettle", "and the gate"):
        assert asyncio.run(frozen.search_report(q)).hits, "it still answers"
    assert frozen.fit.usual() == {"mem": {"asked": 3, "warm": True, "usual": 0.55, "spread": frozen.fit.usual()["mem"]["spread"]}}, \
        "the habit it was handed, and no habit at all for the store nobody handed one for"
    assert frozen.names.rows() == [], "and the tally did not move either"
    live = _fed(FitTracker(warm=3))
    asyncio.run(live.search_report("where is the kettle"))
    assert live.fit.usual()["mem"]["asked"] == 1 and live.fit.usual()["loci"]["asked"] == 1 and live.names.rows(), \
        "as shipped it learns from every question"


def test_learns_is_set_live_and_on_the_board(tmp_path):
    with TestClient(_app(tmp_path)) as c:
        board = {r["key"]: r for r in c.get("/knobs").json()["federation"]}
        assert board["learns"]["default"] is True and board["learns"]["what"]
        assert c.get("/stores").json()["learns"] is True
        assert c.post("/configure", json={"learns": False}).json()["changed"] == {"learns": False}
        assert c.get("/stores").json()["learns"] is False
