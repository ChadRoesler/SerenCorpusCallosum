"""
A learned habit knows which embedder it was learned under, and learned state is
kept beside the config by default (design note, 30 Nov 2026).

A habit is a run of best-hit distances, in the units of the store's embedder: a
store that swaps its embedder moves every distance, and the old habit would judge
the new ones by the wrong yardstick. Pinned here:

- a store's fingerprint is the embedder its root names ("embedding_model" from
  Memory, "embedder" from Loci); one that names none is None, one that does not
  answer is left out
- the fingerprint is saved with the habit and comes back on load
- a store that now names a different embedder has its habit forgotten, and only
  that store's; a store that cannot be reached, or names none, changes nothing
- a snapshot from before fingerprints loads as before and adopts the first name
- in the running app the check runs on the save tick, whether or not anything is
  kept, and /stores says each store's embedder and when its habit was reset
- learned state sits beside the config file unless the yaml says otherwise;
  "" or off keeps nothing; the env wins; no config file keeps nothing
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402

from seren_corpus_callosum import app as app_mod  # noqa: E402
from seren_corpus_callosum.app import create_app  # noqa: E402
from seren_corpus_callosum.config import (  # noqa: E402
    CorpusCallosumConfig, FederationConfig, ServerConfig, StoreConfig, load_config)
from seren_corpus_callosum.federation import Federation  # noqa: E402
from seren_corpus_callosum.learned import SHAPE, STATE_FILE, Keeper, ask_embedders  # noqa: E402

URLS = {"mem": "http://mem", "loci": "http://loci"}
MEM_BESTS = [0.50 + 0.01 * (i % 7) for i in range(30)]
LOCI_BESTS = [1.00 + 0.02 * (i % 5) for i in range(25)]


class Roots:
    """A transport whose stores answer GET / with whatever `roots` says now."""

    def __init__(self, roots: dict):
        self.roots = roots

    async def post_json(self, url, payload, headers=None):
        return {"hits": [], "finder": "lexical"}

    async def get_json(self, url, headers=None, timeout=None):
        v = self.roots.get(url)
        if v is None:
            raise RuntimeError("refused")
        return v


def _stores():
    return [StoreConfig(name=n, type=f"seren_{'memory' if n == 'mem' else n}", url=u) for n, u in URLS.items()]


def _fed() -> Federation:
    fed = Federation(FederationConfig(stores=_stores()), Roots({}))
    fed.fit.seed("mem", MEM_BESTS)
    fed.fit.seed("loci", LOCI_BESTS)
    return fed


def test_a_store_is_fingerprinted_by_the_embedder_its_root_names():
    stores = _stores() + [StoreConfig(name="bare", type="seren_loci", url="http://bare/"),
                          StoreConfig(name="down", type="seren_loci", url="http://down")]
    tx = Roots({"http://mem/": {"service": "SerenMemory", "embedding_model": "model-a (default)"},
                "http://loci/": {"service": "SerenLoci", "embedder": "org/model-a"},
                "http://bare/": {"service": "SerenLoci", "finder": "lexical"}})
    got = asyncio.run(ask_embedders(stores, tx))
    assert got == {"mem": "model-a (default)", "loci": "org/model-a", "bare": None}, "down is unknown: left out"

    class PostOnly:
        async def post_json(self, url, payload, headers=None):
            return {}
    assert asyncio.run(ask_embedders(stores, PostOnly())) == {}, "a transport that cannot GET learns nothing"


def test_the_fingerprint_is_saved_with_the_habit_and_comes_back(tmp_path):
    path = tmp_path / "learned.json"
    fed, keeper = _fed(), Keeper(str(path))
    assert keeper.check_embedders(fed, {"mem": "model-a", "loci": "model-l"}) == [], "first names: adopted"
    assert keeper.save(fed, URLS)
    saved = json.loads(path.read_text(encoding="utf-8"))["fit"]
    assert saved["mem"]["embedder"] == "model-a" and saved["loci"]["embedder"] == "model-l"
    after, again = Federation(FederationConfig(stores=_stores()), Roots({})), Keeper(str(path))
    assert again.load_into(after, URLS) and again.embedders == {"mem": "model-a", "loci": "model-l"}
    assert again.check_embedders(after, {"mem": "model-a", "loci": "model-l"}) == []
    assert after.fit.bests() == fed.fit.bests(), "the same embedders: the habit stands"


def test_a_changed_embedder_forgets_only_that_stores_habit(tmp_path):
    fed, keeper = _fed(), Keeper(None)
    keeper.check_embedders(fed, {"mem": "model-a", "loci": "model-l"})
    assert keeper.check_embedders(fed, {"mem": "model-b", "loci": "model-l"}) == ["mem"]
    assert "mem" not in fed.fit.bests() and fed.fit.bests()["loci"] == LOCI_BESTS
    assert keeper.embedders["mem"] == "model-b" and keeper.reset_at["mem"] and "loci" not in keeper.reset_at
    fed.fit.seed("mem", MEM_BESTS)
    assert keeper.check_embedders(fed, {"mem": "model-b"}) == [], "relearned under the new one"
    assert fed.fit.bests()["mem"] == MEM_BESTS


def test_unknown_or_unnamed_changes_nothing():
    fed, keeper = _fed(), Keeper(None)
    keeper.check_embedders(fed, {"mem": "model-a", "loci": "model-l"})
    before = fed.fit.bests()
    assert keeper.check_embedders(fed, {}) == [], "nobody answered: a store being down wipes nothing"
    assert keeper.check_embedders(fed, {"mem": None, "loci": None}) == [], "naming no embedder says nothing"
    assert fed.fit.bests() == before and keeper.embedders == {"mem": "model-a", "loci": "model-l"}
    assert keeper.reset_at == {}


def test_a_snapshot_from_before_fingerprints_loads_and_adopts_the_first_name(tmp_path):
    path = tmp_path / "learned.json"
    path.write_text(json.dumps({"shape": SHAPE, "saved_at": 1.0,
                                "fit": {"mem": {"url": "http://mem", "bests": MEM_BESTS}},
                                "names": {"rows": [["alice", "garden"]]}}), encoding="utf-8")
    fed, keeper = Federation(FederationConfig(stores=_stores()), Roots({})), Keeper(str(path))
    assert keeper.load_into(fed, URLS) and fed.fit.bests() == {"mem": MEM_BESTS} and keeper.embedders == {}
    assert keeper.check_embedders(fed, {"mem": "model-a"}) == [] and fed.fit.bests() == {"mem": MEM_BESTS}
    assert keeper.check_embedders(fed, {"mem": "model-b"}) == ["mem"], "after adopting, a change is a change"


def test_the_running_app_checks_on_its_tick_and_says_so_in_stores(monkeypatch):
    monkeypatch.setattr(app_mod, "SAVE_EVERY_S", 0.05)
    roots = {"http://mem/": {"embedding_model": "model-a"}, "http://loci/": {"embedder": "model-l"}}
    cfg = CorpusCallosumConfig(server=ServerConfig(bearer_token=""), federation=FederationConfig(stores=_stores()))
    assert cfg.state_path is None, "a config built in code keeps nothing on disk; the check runs anyway"
    with TestClient(create_app(config=cfg, transport=Roots(roots))) as c:
        fed = c.app.state.federation
        fed.fit.seed("mem", MEM_BESTS)
        fed.fit.seed("loci", LOCI_BESTS)
        deadline = time.time() + 5
        while c.get("/stores").json()["learned"]["stores"].get("mem", {}).get("embedder") != "model-a":
            assert time.time() < deadline, "the first check adopts what each store names"
            time.sleep(0.02)
        roots["http://mem/"] = {"embedding_model": "model-b"}          # mem restarted with another embedder
        roots.pop("http://loci/")                                      # and loci went down meanwhile
        while not c.get("/stores").json()["learned"]["stores"]["mem"]["habit_reset_at"]:
            assert time.time() < deadline, "the tick sees the change"
            time.sleep(0.02)
        learned = c.get("/stores").json()["learned"]["stores"]
        assert learned["mem"]["embedder"] == "model-b"
        assert learned["loci"] == {"embedder": "model-l", "habit_reset_at": None}, "down is not a change"
        assert "mem" not in fed.fit.bests() and fed.fit.bests()["loci"] == LOCI_BESTS


def test_learned_state_sits_beside_the_config_unless_told_otherwise(tmp_path, monkeypatch):
    monkeypatch.delenv("SEREN_SCC_STATE_PATH", raising=False)
    y = tmp_path / "seren-corpus-callosum.yaml"
    y.write_text("federation: {}\n", encoding="utf-8")
    assert load_config(str(y)).state_path == str(tmp_path / STATE_FILE), "beside the config, as the overlay is"
    for off in ("state_path: ''\n", "state_path: off\n", "state_path:\n", "state_path: none\n"):
        y.write_text(off, encoding="utf-8")
        assert load_config(str(y)).state_path is None, off
    y.write_text(f"state_path: {tmp_path / 'elsewhere.json'}\n", encoding="utf-8")
    assert load_config(str(y)).state_path == str(tmp_path / "elsewhere.json")
    assert load_config(str(tmp_path / "missing.yaml")).state_path is None, "no config file: nothing kept"
    y.write_text("federation: {}\n", encoding="utf-8")
    monkeypatch.setenv("SEREN_SCC_STATE_PATH", "off")
    assert load_config(str(y)).state_path is None, "the env wins, and can turn it off"
    monkeypatch.setenv("SEREN_SCC_STATE_PATH", "")
    assert load_config(str(y)).state_path is None
    monkeypatch.setenv("SEREN_SCC_STATE_PATH", str(tmp_path / "env.json"))
    assert load_config(str(y)).state_path == str(tmp_path / "env.json")
