"""
Topic edges, both ways (26 Nov 2026).

The topic edges asked the stores that keep topics "what else carries the
packet's tags", newest first, and only Memory could answer. Since Loci grew a
lookup by name (/by_name), a fact store answers too: the packet's topics are
names, and the facts filed under them are the facts about what the packet's
episodes are about. Pinned here:

- the Loci adapter asks /by_name and maps what comes back into marked edges
- the stores take turns, so the first store's matches cannot take every seat
- the question goes along to both, so each can order what matched by it
- a topic made only of names that are on everything in the install is not asked
- a Loci from before the door costs nothing: its edges are simply not there
- a fact asking by its own name (a name edge) never asks its own store
"""
from __future__ import annotations

import asyncio
import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from seren_corpus_callosum.config import FederationConfig, StoreConfig  # noqa: E402
from seren_corpus_callosum.federation import Federation  # noqa: E402
from seren_corpus_callosum.names import NameTally  # noqa: E402

MEM = {"hits": [{"tier": "long", "content": f"episode {i}", "topic": t, "score": 0.9 - i * 0.01, "raw_distance": 0.4 + i * 0.01,
                 "id": f"m{i}", "metadata": {"kind": "core"}} for i, t in enumerate(["seren, kitchen", "garden, tomatoes"])],
       "searched_tiers": ["long"]}
LOCI = {"finder": "hybrid", "hits": [{"id": "f0", "project": "seren-kitchen", "key": "own-mcp-door", "value": "v", "why": None,
                                      "score": 0.9, "match_kind": "hybrid", "raw_distance": 0.9}]}
EPISODES = [{"tier": "short", "content": f"tagged episode {i}", "topic": "kitchen", "matched_topics": ["kitchen"], "overlap": 1,
             "raw_distance": 0.3 + i * 0.1, "id": f"e{i}", "metadata": {}} for i in range(3)]
FACTS = [{"id": f"n{i}", "project": "home-garden", "key": k, "value": "a fact about the garden", "why": "because",
          "score": 0.5, "match_kind": "name", "raw_distance": 0.8, "matched_names": ["tomatoes"]}
         for i, k in enumerate(["tomatoes-need-sun", "tomatoes-in-pots"])]


class Canned:
    def __init__(self, no_door: bool = False):
        self.no_door, self.topic_asks, self.name_asks = no_door, [], []

    async def post_json(self, url, payload, headers=None):
        if url.endswith("/by_topic"):
            self.topic_asks.append(payload)
            return {"topics": payload["topics"], "hits": copy.deepcopy(EPISODES), "searched_tiers": ["short"]}
        if url.endswith("/by_name"):
            if self.no_door:
                raise RuntimeError("404: this Loci has no such route")
            self.name_asks.append(payload)
            return {"names": payload["names"], "hits": copy.deepcopy(FACTS), "finder": "hybrid"}
        return copy.deepcopy(MEM if url.startswith("http://mem") else LOCI)


def _fed(t, names=None, **ov):
    cfg = FederationConfig(stores=[StoreConfig(name="mem", type="seren_memory", url="http://mem"),
                                   StoreConfig(name="loci", type="seren_loci", url="http://loci")],
                           k=60, n_results=10, fetch_multiplier=2,
                           satellite_edges_enabled=False, citation_edges_enabled=False, **ov)
    return Federation(cfg, t, names=names)


def _edges(fed, source="topic-edge"):
    return [f.hit for f in asyncio.run(fed.search_report("q")).hits if f.hit.metadata.get("source") == source]


def test_the_stores_take_turns_and_a_fact_store_answers_by_name():
    t = Canned()
    edges = _edges(_fed(t))                                   # topic edges are on by default, three of them
    assert [e.id for e in edges] == ["e0", "n0", "e1"], "an episode, a fact, an episode: nobody takes every seat"
    fact = edges[1]
    assert fact.store == "loci" and fact.content.startswith("tomatoes-need-sun = a fact about the garden")
    assert fact.metadata["matched_topics"] == ["tomatoes"] and fact.metadata["overlap"] == 1 and fact.base_relevance == 0.0
    assert fact.metadata["project"] == "home-garden" and fact.metadata["key"] == "tomatoes-need-sun"
    assert t.name_asks[0]["names"] == t.topic_asks[0]["topics"] == ["seren", "kitchen", "garden", "tomatoes"]
    assert t.name_asks[0]["query"] == t.topic_asks[0]["query"] == "q", "the question goes to both"
    assert set(t.name_asks[0]["exclude_ids"]) == {"m0", "m1", "f0"}, "never something already in the packet"


def test_a_topic_that_is_only_a_common_name_is_not_asked():
    tally = NameTally(warm=5, share=0.5)
    tally.note([{"seren", "x"}] * 6)
    t = Canned()
    _edges(_fed(t, names=tally))
    assert t.topic_asks[0]["topics"] == ["kitchen", "garden", "tomatoes"] == t.name_asks[0]["names"], \
        "the install's own name is on everything and finds everything"


def test_a_loci_from_before_the_door_costs_nothing():
    t = Canned(no_door=True)
    edges = _edges(_fed(t))
    assert [e.id for e in edges] == ["e0", "e1", "e2"] and not t.name_asks, "the episodes ride as they always did"


def test_edges_off_asks_nobody():
    t = Canned()
    assert not _edges(_fed(t, edges_enabled=False)) and not t.topic_asks and not t.name_asks


def test_a_fact_asking_by_its_own_name_never_asks_its_own_store():
    t = Canned()
    edges = _edges(_fed(t, edges_enabled=False, name_budget=2), "name-edge")
    assert t.topic_asks and not t.name_asks, "f0 asked Memory by its name and did not ask Loci for its own siblings"
    assert [e.id for e in edges] == ["e0", "e1"] and all(e.metadata["edge_of"] == "f0" for e in edges)


# -- the witness (26 Nov 2026): one tag set per memory, and a word alone needs a second -------
def _witnessed(*witnesses, distance=0.8):
    return [{"id": f"w{i}", "project": "seren-hippocampus", "key": f"fact-{i}", "value": "v", "why": None, "score": 0.5,
             "match_kind": "name", "raw_distance": distance, "matched_names": ["sleep"], "strength": 4.9, "witness": w}
            for i, w in enumerate(witnesses)]


class Witnessing(Canned):
    def __init__(self, facts):
        super().__init__()
        self.facts = facts

    async def post_json(self, url, payload, headers=None):
        if url.endswith("/by_name"):
            self.name_asks.append(payload)
            return {"names": payload["names"], "hits": copy.deepcopy(self.facts), "finder": "hybrid"}
        return await super().post_json(url, payload, headers)


def test_the_topics_go_to_a_fact_store_as_they_came_one_set_per_memory():
    t = Canned()
    _edges(_fed(t, edge_witness=True))
    assert t.name_asks[0]["sets"] == [["seren", "kitchen"], ["garden", "tomatoes"]], "who came with whom"
    assert t.name_asks[0]["n_results"] == 9 and t.topic_asks[0]["n_results"] == 3, \
        "a store that can be turned away is asked for spares; Memory for the budget, as always"
    assert t.name_asks[0]["witness_first"] is True and t.name_asks[0]["own_share"] == 0.5, \
        "and it is asked to sort the vouched first, by the same half this side reads by"
    assert "sets" not in t.topic_asks[0], "Memory matches whole tags and is not sent them"
    tally = NameTally(warm=5, share=0.5)
    tally.note([{"seren", "x"}] * 6)
    t = Canned()
    _edges(_fed(t, names=tally, edge_witness=True))
    assert t.name_asks[0]["sets"] == [["kitchen"], ["garden", "tomatoes"]], "a name that is on everything vouches for nothing"


def test_a_fact_answering_to_one_word_of_its_key_stays_home():
    t = Witnessing(_witnessed("word", "chamber", "word", "pair", "key"))
    facts = [e for e in _edges(_fed(t, edge_budget=6, edge_witness=True)) if e.store == "loci"]
    assert [e.id for e in facts] == ["w1", "w3", "w4"], "the chamber, the pair and the key ride; a word alone does not"
    assert [e.metadata["witness"] for e in facts] == ["chamber", "pair", "key"] and facts[0].metadata["strength"] == 4.9


def test_a_word_alone_rides_when_the_fact_sits_near_the_question():
    from seren_corpus_callosum.fit import FitTracker

    def loci_edges(distance, habit, **ov):
        cfg = FederationConfig(stores=[StoreConfig(name="mem", type="seren_memory", url="http://mem"),
                                       StoreConfig(name="loci", type="seren_loci", url="http://loci")],
                               k=60, n_results=10, fetch_multiplier=2, edge_budget=6, edge_witness=True,
                               satellite_edges_enabled=False, citation_edges_enabled=False, **ov)
        fit = FitTracker(warm=3)
        for d in habit:
            fit.note("loci", d)
        fed = Federation(cfg, Witnessing(_witnessed("word", distance=distance)), fit=fit)
        return [e for e in _edges(fed) if e.store == "loci"]

    usual = [0.8, 0.9, 1.0, 1.1, 1.2]
    near = loci_edges(0.95, usual)
    assert [e.metadata["witness"] for e in near] == ["near"], "as near as this store's usual best answer: the question vouches"
    assert loci_edges(1.15, usual) == [], "farther than its usual: nothing vouches"
    assert loci_edges(0.5, []) == [], "no habit yet: nothing vouches, however near"
    # where "near" is drawn is a knob (name_near), in spreads inside the store's usual
    assert [e.metadata["witness"] for e in loci_edges(1.15, usual, name_near=-4.0)] == ["near"], "loosened, the farther one rides"
    assert loci_edges(0.95, usual, name_near=4.0) == [], "tightened past the clip, nothing is near enough"


def test_a_store_that_names_no_witness_is_taken_at_its_word():
    t = Canned()                                             # FACTS carry no witness: a Loci from before the rule
    assert [e.id for e in _edges(_fed(t)) if e.store == "loci"] == ["n0"]


# -- the witness, the other way round: what a fact brings by its own name ---------------------
TAGGED = [("e-chamber", "kitchen", 0.8), ("e-word", "door", 0.8), ("e-two", "mcp, door", 0.8),
          ("e-key", "own-mcp-door", 0.8), ("e-near", "door", 0.3)]


class Tagged(Canned):
    async def post_json(self, url, payload, headers=None):
        if url.endswith("/by_topic"):
            self.topic_asks.append(payload)
            return {"topics": payload["topics"], "searched_tiers": ["short"],
                    "hits": [{"tier": "short", "content": i, "topic": tags, "matched_topics": [tags.split(",")[0]], "overlap": 1,
                              "raw_distance": d, "id": i, "metadata": {}} for i, tags, d in TAGGED]}
        return await super().post_json(url, payload, headers)


def _name_edges(habit, **ov):
    from seren_corpus_callosum.fit import FitTracker
    fit = FitTracker(warm=3)
    for store, distances in habit.items():
        for d in distances:
            fit.note(store, d)
    cfg = FederationConfig(stores=[StoreConfig(name="mem", type="seren_memory", url="http://mem"),
                                   StoreConfig(name="loci", type="seren_loci", url="http://loci")],
                           k=60, n_results=10, fetch_multiplier=2, edges_enabled=False, name_budget=6,
                           satellite_edges_enabled=False, citation_edges_enabled=False, **{"edge_witness": True, **ov})
    return {e.id: e.metadata.get("witness") for e in _edges(Federation(cfg, Tagged(), fit=fit), "name-edge")}


def test_what_a_fact_brings_on_one_word_of_its_key_stays_home():
    # f0 is seren-kitchen / own-mcp-door, on the subject only because it shares a name with
    # the lead memories. An episode tagged just 'door' could be any door.
    assert _name_edges({}) == {"e-chamber": "chamber", "e-two": "key", "e-key": "key"}, \
        "its chamber, or most of its key; one word of three brings nothing"


def test_words_name_a_fact_when_they_have_half_of_its_own():
    fed = _fed(Canned())
    long_key = ("seren-hippocampus", "the-whole-sleep-cycle-overview-map")
    assert fed._names_vouch(*long_key, {"sleep"}) is None, "one word of a sentence"
    assert fed._names_vouch(*long_key, {"sleep", "cycle"}) == "pair"
    assert fed._names_vouch(*long_key, {"sleep", "hippocampus"}) == "chamber"
    assert fed._names_vouch("alice", "vpn-access", {"vpn"}) == "key", "a short key is nearly a name"
    assert fed._names_vouch("birds-eye-camera", "the-route", {"birds"}) is None, "one word of three is not the chamber"


def test_a_word_alone_rides_when_the_episode_sits_near_the_question():
    usual = {"mem": [0.5, 0.55, 0.6, 0.65, 0.7]}
    got = _name_edges(usual)
    assert got.get("e-near") == "near" and "e-word" not in got, "as near as Memory's usual best: the question vouches"
    assert "e-near" not in _name_edges(usual, name_near=4.0), "the line is a knob: past the clip nothing is near enough"
    assert _name_edges(usual, name_near=-4.0).get("e-word") == "near", "and loosened, any door will do"


def test_a_strong_fact_brings_what_it_asks_for():
    got = _name_edges({"loci": [1.2, 1.25, 1.3, 1.35, 1.4]})          # f0 sits at 0.9: far inside its store's usual
    assert set(got) == {i for i, _t, _d in TAGGED} and set(got.values()) == {"strong"}, \
        "the question itself vouches for the fact, so its words are the subject"
    # how strong is a knob (name_strong): past the clip no fact is, and this one is back to asking by agreement
    assert _name_edges({"loci": [1.2, 1.25, 1.3, 1.35, 1.4]}, name_strong=4.0) == \
        {"e-chamber": "chamber", "e-two": "key", "e-key": "key"}


# -- every one of those is a knob, and off as shipped (29 Nov 2026) ----------------------------
# Built always-on on the 26th, then measured through Probe: level with 5.8.0 on 59 briefings, and
# the witness cost answers on keys shaped like a path. So what a Callosum does when nobody asks
# is what 5.8.0 did, and these pin that.
def test_as_shipped_nothing_is_held_to_a_witness():
    t = Witnessing(_witnessed("word", "chamber", "word", "pair", "key"))
    facts = [e for e in _edges(_fed(t, edge_budget=6)) if e.store == "loci"]
    assert [e.id for e in facts] == ["w0", "w1", "w2"], "what the store sent rides, in the order it sent it"
    ask = t.name_asks[0]
    assert ask["n_results"] == 6 and not {"sets", "witness_first", "own_share", "order"} & set(ask), \
        "asked for the budget and nothing else: the request 5.8.0 made"
    assert "order" not in t.topic_asks[0] and "sets" not in t.topic_asks[0]


def test_as_shipped_a_fact_agrees_on_any_name_it_shares_and_what_it_brings_rides():
    got = _name_edges({}, edge_witness=False)
    assert got == {i: None for i, _t, _d in TAGGED}, "all five episodes, none of them examined or marked"


def test_the_order_the_stores_rank_by_is_asked_for_only_when_it_is_not_the_shipped_one():
    t = Canned()
    _edges(_fed(t, edge_order="rarity"))
    assert t.topic_asks[0]["order"] == "rarity" == t.name_asks[0]["order"], "both kinds of store are asked the same way"
    t = Canned()
    _edges(_fed(t, edges_enabled=False, name_budget=2, edge_order="rarity"), "name-edge")
    assert t.topic_asks[0]["order"] == "rarity", "and so is what a fact asks by its own name"
    t = Canned()
    _edges(_fed(t))
    assert "order" not in t.topic_asks[0] and "order" not in t.name_asks[0], "a store from before the field is sent nothing new"


def test_how_much_of_its_own_words_names_a_thing_is_a_number():
    third = _fed(Canned(), witness_share=0.3)
    assert third._names_vouch("birds-eye-camera", "the-route", {"birds"}) == "chamber", "one word of three, at a third"
    assert third._names_vouch("helix", "auth-jwt-leeway", {"auth"}) == "key", "the head of a key shaped like a path"
    assert _fed(Canned())._names_vouch("helix", "auth-jwt-leeway", {"auth"}) is None, "which the half turns away"
    whole = _fed(Canned(), witness_share=1.0)
    assert whole._names_vouch("alice", "vpn-access", {"vpn"}) is None, "at the whole, half a key is not its name"
    assert whole._names_vouch("alice", "vpn-access", {"vpn", "access"}) == "key"
    t = Canned()
    _edges(_fed(t, edge_witness=True, witness_share=0.3))
    assert t.name_asks[0]["own_share"] == 0.3, "and the fact store is told the same number"


def test_the_edge_knobs_are_read_and_a_value_it_cannot_read_is_the_default():
    names = ("edge_order", "edge_witness", "witness_share", "name_near", "name_strong")
    read = lambda d: tuple(getattr(FederationConfig.from_dict(d), k) for k in names)   # noqa: E731
    assert read({}) == ("count", False, 0.5, 0.0, 1.0), "as shipped"
    assert read({"edge_order": "rarity", "edge_witness": True, "witness_share": 0.3, "name_near": -0.5, "name_strong": 2}) == \
        ("rarity", True, 0.3, -0.5, 2.0)
    assert read({"edge_order": "sideways", "witness_share": 7, "name_near": "soon", "name_strong": None}) == \
        ("count", False, 1.0, 0.0, 1.0), "an unknown order is the count, a share is held to 0..1, a word is not a number"


def test_the_edge_knobs_are_live_and_on_the_board(tmp_path):
    from fastapi.testclient import TestClient
    from seren_corpus_callosum.app import create_app
    from seren_corpus_callosum.config import load_config
    app = create_app(load_config(str(tmp_path / "nope.yaml")))
    shipped = {"edge_order": "count", "edge_witness": False, "witness_share": 0.5, "name_near": 0.0, "name_strong": 1.0}
    want = {"edge_order": "rarity", "edge_witness": True, "witness_share": 0.3, "name_near": -0.5, "name_strong": 2.0}
    with TestClient(app) as c:
        board = {r["key"]: r for r in c.get("/knobs").json()["federation"]}
        for key, default in shipped.items():
            assert board[key]["default"] == default and board[key]["runtime_settable"] is True and board[key]["what"], key
        assert {k: c.get("/stores").json()[k] for k in shipped} == shipped
        r = c.post("/configure", json=want)
        assert r.status_code == 200 and r.json()["changed"] == want
        st = c.get("/stores").json()
        assert {k: st[k] for k in want} == want and set(want) <= set(st["supported_knobs"])
        assert {k: getattr(app.state.federation._config, k) for k in want} == want, "the rebuilt fan reads them"
        assert c.post("/configure", json={"edge_order": "sideways"}).status_code == 422
        assert c.get("/stores").json()["edge_order"] == "rarity", "a word it does not know changes nothing"
        assert c.post("/configure", json={"witness_share": 9}).json()["changed"] == {"witness_share": 1.0}


# -- which rows radiate (26 Nov 2026): the edge_rows knob ---------------------------------------
# MEM's two rows: m0 tagged "seren, kitchen" at 0.40, m1 tagged "garden, tomatoes" at 0.41.
# LOCI's one row: f0, seren-kitchen / own-mcp-door.
def _asked(habit=None, **ov):
    from seren_corpus_callosum.fit import FitTracker
    fit = FitTracker(warm=3)
    for d in habit or []:
        fit.note("mem", d)
    cfg = FederationConfig(stores=[StoreConfig(name="mem", type="seren_memory", url="http://mem"),
                                   StoreConfig(name="loci", type="seren_loci", url="http://loci")],
                           k=60, n_results=10, fetch_multiplier=2,
                           satellite_edges_enabled=False, citation_edges_enabled=False, **ov)
    t = Canned()
    rows = [f for f in asyncio.run(Federation(cfg, t, fit=fit).search_report("q")).hits if f.rrf_score != 0.0]
    return t, {f.hit.id: (f.hit.metadata or {}).get("radiates") for f in rows}


FAR, NEAR = [0.18, 0.19, 0.20, 0.21, 0.22], [0.48, 0.49, 0.50, 0.51, 0.52]   # Memory's usual best, against rows at 0.40 and 0.41


def test_by_default_every_row_radiates_as_it_always_did():
    t, marks = _asked(FAR)
    assert t.topic_asks[0]["topics"] == ["seren", "kitchen", "garden", "tomatoes"] and not any(marks.values())


def test_on_the_subject_by_agreement_a_rows_tags_name_the_other_stores_fact():
    # Memory's usual best is 0.2, so both of its rows (0.40, 0.41) are far for it: neither is strong.
    t, marks = _asked(FAR, edge_rows="subject")
    assert t.topic_asks[0]["topics"] == ["seren", "kitchen"] == t.name_asks[0]["names"], \
        "the kitchen memory names the kitchen fact; the garden memory names nothing the other store answered with"
    assert "sets" not in t.name_asks[0], "which rows speak is one knob, how they are sent another"
    assert marks == {"m0": "agreement", "m1": None, "f0": None}, "and the packet says who spoke"
    t, _marks = _asked(FAR, edge_rows="subject", edge_witness=True)
    assert t.name_asks[0]["sets"] == [["seren", "kitchen"]], "together: only the speaking row's tags, as one set"


def test_on_the_subject_by_strength_a_row_as_near_as_its_stores_usual_best():
    t, marks = _asked(NEAR, edge_rows="subject")
    assert t.topic_asks[0]["topics"] == ["seren", "kitchen", "garden", "tomatoes"]
    assert marks["m0"] == "agreement" and marks["m1"] == "strength"


def test_a_store_with_no_habit_yet_radiates_as_before():
    t, marks = _asked([], edge_rows="subject")
    assert t.topic_asks[0]["topics"] == ["seren", "kitchen", "garden", "tomatoes"], "cannot tell is not a no"
    assert marks["m1"] == "no habit yet"


def test_nothing_on_the_subject_asks_nobody():
    from seren_corpus_callosum.fit import FitTracker
    fit = FitTracker(warm=3)
    for d in FAR:
        fit.note("mem", d)
    cfg = FederationConfig(stores=[StoreConfig(name="mem", type="seren_memory", url="http://mem"),
                                   StoreConfig(name="loci", type="seren_loci", url="http://loci")],
                           k=60, n_results=10, fetch_multiplier=2, edge_rows="subject",
                           satellite_edges_enabled=False, citation_edges_enabled=False)

    class Strangers(Canned):
        async def post_json(self, url, payload, headers=None):
            got = await super().post_json(url, payload, headers)
            if url.startswith("http://mem") and "searched_tiers" in got and not url.endswith("/by_topic"):
                got["hits"][0]["topic"] = "climbing, rope"
            return got

    t = Strangers()
    edges = _edges(Federation(cfg, t, fit=fit))
    assert not edges and not t.topic_asks and not t.name_asks, "an off-subject packet brings no strangers"


def test_the_edge_rows_knob_is_read_and_refuses_a_word_it_does_not_know():
    assert FederationConfig.from_dict({"edge_rows": "subject"}).edge_rows == "subject"
    assert FederationConfig.from_dict({"edge_rows": "sideways"}).edge_rows == "all"
    assert FederationConfig.from_dict({}).edge_rows == "all"


def test_the_edge_rows_knob_is_live_and_on_the_board(tmp_path):
    from fastapi.testclient import TestClient
    from seren_corpus_callosum.app import create_app
    from seren_corpus_callosum.config import load_config
    app = create_app(load_config(str(tmp_path / "nope.yaml")))
    with TestClient(app) as c:
        row = {r["key"]: r for r in c.get("/knobs").json()["federation"]}["edge_rows"]
        assert row["default"] == "all" and row["runtime_settable"] is True and row["what"]
        r = c.post("/configure", json={"edge_rows": "subject"})
        assert r.status_code == 200 and r.json()["changed"] == {"edge_rows": "subject"}
        st = c.get("/stores").json()
        assert st["edge_rows"] == "subject" and "edge_rows" in st["supported_knobs"]
        assert app.state.federation._config.edge_rows == "subject", "the rebuilt fan reads it"
        assert c.post("/configure", json={"edge_rows": "sideways"}).status_code == 422
        assert c.get("/stores").json()["edge_rows"] == "subject", "a word it does not know changes nothing"
