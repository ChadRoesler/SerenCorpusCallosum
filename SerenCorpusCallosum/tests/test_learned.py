"""
What the Callosum learns from its traffic survives a restart (state_path, 30 Nov 2026).

Each store's habit (fit.py) and the names tally (names.py) are learned from every
question. They used to start empty at every start, so after a deploy the set-aside
sat idle until each store had answered WARM questions. Pinned here:

- no state_path (a config built in code, or no config file): nothing is written or
  read, every start is cold (the default beside a config file: test_learned_fingerprint.py)
- a round trip: what was learned, saved, comes back into a new federation equal
- a save is atomic and only happens when something was learned since the last
- a missing, corrupt or other-shaped snapshot is a cold start, never a crash
- a store that moved to another url starts cold; one that is gone is dropped
- the app loads the snapshot at start, saves it at shutdown, and says so in /stores
- /configure and adding a store keep what was learned
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402

from seren_corpus_callosum.app import create_app  # noqa: E402
from seren_corpus_callosum.config import (  # noqa: E402
    CorpusCallosumConfig, FederationConfig, ServerConfig, StoreConfig, load_config)
from seren_corpus_callosum.federation import Federation  # noqa: E402
from seren_corpus_callosum.learned import SHAPE, Keeper  # noqa: E402

URLS = {"mem": "http://mem", "loci": "http://loci"}
MEM_BESTS = [0.50 + 0.01 * (i % 7) for i in range(30)]
LOCI_BESTS = [1.00 + 0.02 * (i % 5) for i in range(25)]
ROWS = [["alice", "garden"], ["alice", "deploy"], ["node-a", "deploy"]] * 80


class FakeTransport:
    async def post_json(self, url: str, payload: dict, headers: dict = None) -> dict:
        return {"hits": [], "finder": "lexical"}


def _fed_cfg() -> FederationConfig:
    return FederationConfig(k=60, n_results=10, fetch_multiplier=2, per_store_timeout_s=5.0,
                            stores=[StoreConfig(name=n, type=f"seren_{'memory' if n == 'mem' else n}", url=u)
                                    for n, u in URLS.items()])


def _fed() -> Federation:
    return Federation(_fed_cfg(), FakeTransport())


def _taught() -> Federation:
    fed = _fed()
    fed.fit.seed("mem", MEM_BESTS)
    fed.fit.seed("loci", LOCI_BESTS)
    fed.names.note(ROWS)
    return fed


def _app_cfg(state_path=None) -> CorpusCallosumConfig:
    return CorpusCallosumConfig(server=ServerConfig(bearer_token=""), federation=_fed_cfg(),
                                state_path=str(state_path) if state_path else None)


def test_blank_is_the_default_and_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("SEREN_SCC_STATE_PATH", raising=False)
    assert CorpusCallosumConfig().state_path is None
    assert load_config(str(tmp_path / "missing.yaml")).state_path is None
    keeper = Keeper(None)
    assert not keeper.enabled and not keeper.save(_taught(), URLS) and not keeper.load_into(_fed(), URLS)
    with TestClient(create_app(config=_app_cfg(), transport=FakeTransport())) as c:
        assert c.get("/stores").json()["learned"] == {"path": None, "loaded_from_disk": False,
                                                       "loaded_at": None, "saved_at": None, "error": None,
                                                       "stores": {}}
    assert list(tmp_path.iterdir()) == [], "nothing written anywhere it was pointed"


def test_the_setting_comes_from_yaml_or_env(tmp_path, monkeypatch):
    y = tmp_path / "scc.yaml"
    y.write_text(f"state_path: {tmp_path / 'learned.json'}\n", encoding="utf-8")
    monkeypatch.delenv("SEREN_SCC_STATE_PATH", raising=False)
    assert load_config(str(y)).state_path == str(tmp_path / "learned.json")
    monkeypatch.setenv("SEREN_SCC_STATE_PATH", str(tmp_path / "other.json"))
    assert load_config(str(y)).state_path == str(tmp_path / "other.json"), "env wins last"


def test_a_round_trip_brings_back_the_habit_and_the_tally(tmp_path):
    path = tmp_path / "state" / "learned.json"
    before = _taught()
    assert Keeper(str(path)).save(before, URLS) and path.is_file()
    assert not path.with_name(path.name + ".tmp").exists(), "written through a temp file, then replaced"
    after = _fed()
    keeper = Keeper(str(path))
    assert keeper.load_into(after, URLS) and keeper.loaded_from_disk
    assert after.fit.bests() == before.fit.bests()
    assert after.fit.usual() == before.fit.usual(), "the same habit: warm, same usual, same spread"
    assert after.names.rows() == before.names.rows()
    assert after.names.usual() == before.names.usual() and after.names.common("alice")


def test_a_save_happens_only_when_something_was_learned(tmp_path):
    path = tmp_path / "learned.json"
    fed, keeper = _taught(), Keeper(str(path))
    assert keeper.save_if_changed(fed, URLS)
    first = keeper.saved_at
    assert not keeper.save_if_changed(fed, URLS), "nothing new: no write"
    fed.fit.note("mem", 0.51)
    assert keeper.save_if_changed(fed, URLS) and keeper.saved_at >= first


def test_a_missing_corrupt_or_other_shaped_snapshot_is_a_cold_start(tmp_path):
    path = tmp_path / "learned.json"
    keeper = Keeper(str(path))
    assert not keeper.load_into(_fed(), URLS) and keeper.error is None, "missing: a cold start, no error"
    for bad in ("{not json", json.dumps([1, 2]), json.dumps({"shape": SHAPE + 1, "fit": {}, "names": {}}),
                json.dumps({"shape": SHAPE, "fit": {"mem": {"url": "http://mem", "bests": ["x"]}}, "names": {}})):
        path.write_text(bad, encoding="utf-8")
        fed, keeper = _fed(), Keeper(str(path))
        assert not keeper.load_into(fed, URLS) and keeper.error, bad
        assert fed.fit.bests() == {} and fed.names.rows() == [], "nothing half-loaded"


def test_a_moved_store_starts_cold_and_a_gone_one_is_dropped(tmp_path):
    path = tmp_path / "learned.json"
    Keeper(str(path)).save(_taught(), URLS)
    fed = _fed()
    assert Keeper(str(path)).load_into(fed, {"mem": "http://node-b:7420"})
    assert fed.fit.bests() == {}, "mem moved to another url, loci is gone"
    assert fed.names.rows() == _taught().names.rows(), "the tally is the install's, not a store's"


def test_the_app_loads_at_start_saves_at_shutdown_and_says_so(tmp_path):
    path = tmp_path / "learned.json"
    with TestClient(create_app(config=_app_cfg(path), transport=FakeTransport())) as c:
        fed = c.app.state.federation
        fed.fit.seed("mem", MEM_BESTS)
        fed.names.note(ROWS)
        learned = c.get("/stores").json()["learned"]
        assert learned["path"] == str(path) and not learned["loaded_from_disk"] and learned["saved_at"] is None
    assert path.is_file(), "shutdown saved what was learned"
    with TestClient(create_app(config=_app_cfg(path), transport=FakeTransport())) as c:
        body = c.get("/stores").json()
        assert body["learned"]["loaded_from_disk"] and body["learned"]["loaded_at"]
        assert body["fit"]["mem"]["asked"] == len(MEM_BESTS) and body["fit"]["mem"]["warm"]
        assert body["names"]["rows"] == len(ROWS) and "alice" in body["names"]["common"]


def test_configure_and_adding_a_store_keep_what_was_learned(tmp_path):
    path = tmp_path / "learned.json"
    Keeper(str(path)).save(_taught(), URLS)
    with TestClient(create_app(config=_app_cfg(path), transport=FakeTransport())) as c:
        loaded = c.app.state.federation.fit.bests()
        assert loaded and c.post("/configure", json={"k": 30}).status_code == 200
        assert c.app.state.federation.fit.bests() == loaded
        assert c.app.state.federation.names.rows() == _taught().names.rows()
        r = c.post("/stores", json={"name": "extra", "type": "seren_loci", "url": "http://node-c:7422"})
        assert r.status_code == 200, r.text
        assert c.app.state.federation.fit.bests() == loaded, "a rebuild for a new store keeps the habit"
        assert c.app.state.federation.names.rows() == _taught().names.rows()
