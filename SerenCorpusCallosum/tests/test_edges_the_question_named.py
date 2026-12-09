"""
The question's names (edge_said, edge_words; 6 Dec 2026).

A topic edge follows tags borrowed from the rows the search returned, and a
name edge follows the words of a fact's key. Both are two hops from the
question, and on a real memory nine in ten of them were strangers: a question
about a game board found a fact keyed for a pair of eyes, and 'eyes' found a
note about a song. What told the useful ones apart was not how far off they
sat nor how rare the shared tag was, but whether the tag was a word of the
question, and whether the row held the question's words. Pinned here:

- what a question says: its words without the filler; a name is said when one
  of its words is one of the question's, or a plural of it, and never by a
  spelling slip
- as shipped nothing changes: every tag on the packet's rows is asked
- edge_said: only the tags the question said are asked, of both kinds of store,
  and a question that says none of them asks nobody
- edge_words: a row rides only if it holds that share of the question's words,
  says the share it holds, and the stores are asked for spares
- a fact asking by its own name offers only the names the question said, and
  what it brings is held to the same share
- both are knobs: read from the config, set live, and on the board
"""
from __future__ import annotations

import asyncio
import copy

from seren_corpus_callosum.config import FederationConfig, StoreConfig
from seren_corpus_callosum.federation import Federation
from seren_corpus_callosum.names import question_words, said, words_held

Q = "Do the tomatoes in the garden need sun?"
MEM = {"hits": [{"tier": "long", "content": f"episode {i}", "topic": t, "score": 0.9 - i * 0.01, "raw_distance": 0.4 + i * 0.01,
                 "id": f"m{i}", "metadata": {"kind": "core"}} for i, t in enumerate(["seren, kitchen", "garden, tomatoes"])],
       "searched_tiers": ["long"]}
LOCI = {"finder": "hybrid", "hits": [{"id": "f0", "project": "seren-kitchen", "key": "own-mcp-door", "value": "v", "why": None,
                                      "score": 0.9, "match_kind": "hybrid", "raw_distance": 0.9}]}
EPISODES = [{"tier": "short", "content": text, "topic": "garden", "matched_topics": ["garden"], "overlap": 1,
             "raw_distance": 0.3 + i * 0.1, "id": f"e{i}", "metadata": {}}
            for i, text in enumerate(["the garden gate squeaks in the wind", "the tomatoes in the garden need sun in june",
                                      "a note about nothing much"])]
FACTS = [{"id": f"n{i}", "project": "home-garden", "key": k, "value": v, "why": None, "score": 0.5, "match_kind": "name",
          "raw_distance": 0.8, "matched_names": ["tomatoes"]}
         for i, (k, v) in enumerate([("tomatoes-need-sun", "the tomatoes in the garden need six hours of it"),
                                     ("tomatoes-in-pots", "a pot on the step will do")])]


class Canned:
    def __init__(self):
        self.topic_asks, self.name_asks = [], []

    async def post_json(self, url, payload, headers=None):
        if url.endswith("/by_topic"):
            self.topic_asks.append(payload)
            return {"topics": payload["topics"], "hits": copy.deepcopy(EPISODES), "searched_tiers": ["short"]}
        if url.endswith("/by_name"):
            self.name_asks.append(payload)
            return {"names": payload["names"], "hits": copy.deepcopy(FACTS), "finder": "hybrid"}
        return copy.deepcopy(MEM if url.startswith("http://mem") else LOCI)


def _fed(t, **ov):
    cfg = FederationConfig(stores=[StoreConfig(name="mem", type="seren_memory", url="http://mem"),
                                   StoreConfig(name="loci", type="seren_loci", url="http://loci")],
                           k=60, n_results=10, fetch_multiplier=2,
                           satellite_edges_enabled=False, citation_edges_enabled=False, **ov)
    return Federation(cfg, t)


def _edges(fed, question=Q, source="topic-edge"):
    return [f.hit for f in asyncio.run(fed.search_report(question)).hits if f.hit.metadata.get("source") == source]


def test_what_a_question_says():
    asked = question_words(Q)
    assert asked == {"tomatoes", "garden", "need", "sun"}, "its words, without the filler and the two-letter ones"
    assert question_words("who is it") == {"who", "is", "it"}, "all filler: every word is kept, it has nothing else"
    assert said("garden", asked) and said("home-garden", asked), "one word of a name is enough to have said it"
    assert said("gardens", asked) and said("garden", {"gardens"}), "a plural, either way round"
    assert not said("stories", {"stores"}), "one letter apart is another word: backups are not a tale"
    assert not said("kitchen", asked) and not said("", asked)
    assert words_held("The tomatoes need SUN.", asked) == 0.75
    assert words_held("anything", set()) == 1.0, "a question with no words holds nothing against a row"


def test_as_shipped_every_tag_on_the_packet_is_asked_and_every_row_rides():
    assert (FederationConfig().edge_said, FederationConfig().edge_words) == (False, 0.0)
    t = Canned()
    edges = _edges(_fed(t))
    assert t.topic_asks[0]["topics"] == ["seren", "kitchen", "garden", "tomatoes"] == t.name_asks[0]["names"]
    assert [e.id for e in edges] == ["e0", "n0", "e1"] and t.topic_asks[0]["n_results"] == 3
    assert all("words_held" not in e.metadata for e in edges), "nothing is examined, so nothing is marked"


def test_only_a_tag_the_question_said_is_asked():
    t = Canned()
    edges = _edges(_fed(t, edge_said=True))
    assert t.topic_asks[0]["topics"] == ["garden", "tomatoes"] == t.name_asks[0]["names"], \
        "the kitchen was on a row the search returned; the question never said it"
    assert [e.id for e in edges] == ["e0", "n0", "e1"], "what the said tags find rides as before"


def test_a_question_that_says_none_of_the_tags_asks_nobody():
    t = Canned()
    assert _edges(_fed(t, edge_said=True), "when is the meeting") == []
    assert not t.topic_asks and not t.name_asks, "no call is made for a tag nobody said"


def test_a_row_rides_only_if_it_holds_enough_of_the_question():
    t = Canned()
    edges = _edges(_fed(t, edge_words=0.5))
    assert [e.id for e in edges] == ["e1", "n0"], "the gate holds one word of four and the pot one; they stay home"
    assert [e.metadata["words_held"] for e in edges] == [1.0, 1.0], "and what rides says how much it holds"
    assert t.topic_asks[0]["n_results"] == 9 == t.name_asks[0]["n_results"], \
        "asked for spares: a row turned away must not leave its seat empty"
    assert t.topic_asks[0]["topics"] == ["seren", "kitchen", "garden", "tomatoes"], "which tags are asked is the other knob"
    loose = _edges(_fed(Canned(), edge_words=0.25))
    assert [e.id for e in loose] == ["e0", "n0", "e1"], "at a quarter the gate and the pot are in again, the empty note is not"


def test_the_two_together():
    t = Canned()
    edges = _edges(_fed(t, edge_said=True, edge_words=0.5))
    assert t.topic_asks[0]["topics"] == ["garden", "tomatoes"] and [e.id for e in edges] == ["e1", "n0"]


def test_a_fact_offers_only_the_names_the_question_said():
    t = Canned()
    edges = _edges(_fed(t, edges_enabled=False, name_budget=2, edge_said=True), "is the kitchen door open", "name-edge")
    assert t.topic_asks[0]["topics"] == ["seren-kitchen", "own-mcp-door", "kitchen"], \
        "its chamber and its key each hold a word of the question; 'seren' was never said"
    assert [e.metadata["edge_of"] for e in edges] == ["f0", "f0"]
    t = Canned()
    assert _edges(_fed(t, edges_enabled=False, name_budget=2, edge_said=True), Q, "name-edge") == []
    assert not t.topic_asks, "a fact with no name the question said asks nothing"


def test_what_a_fact_brings_is_held_to_the_same_share():
    t = Canned()
    edges = _edges(_fed(t, edges_enabled=False, name_budget=3, edge_words=0.5), "the garden gate", "name-edge")
    assert {e.id for e in edges} == {"e0", "e1"}, "the gate holds both words and the tomatoes one of two; the empty note none"
    assert {e.id: e.metadata["words_held"] for e in edges} == {"e0": 1.0, "e1": 0.5}


def test_the_knobs_are_read_and_a_value_that_cannot_be_read_is_the_default():
    read = lambda d: (FederationConfig.from_dict(d).edge_said, FederationConfig.from_dict(d).edge_words)   # noqa: E731
    assert read({}) == (False, 0.0), "as shipped"
    assert read({"edge_said": True, "edge_words": 0.25}) == (True, 0.25)
    assert read({"edge_words": 7}) == (False, 1.0), "a share is held to 0..1"
    assert read({"edge_words": "lots"}) == (False, 0.0), "and a word is not a number"


def test_the_knobs_are_live_and_on_the_board(tmp_path):
    from fastapi.testclient import TestClient
    from seren_corpus_callosum.app import create_app
    from seren_corpus_callosum.config import load_config
    app = create_app(load_config(str(tmp_path / "nope.yaml")))
    shipped, want = {"edge_said": False, "edge_words": 0.0}, {"edge_said": True, "edge_words": 0.25}
    with TestClient(app) as c:
        board = {r["key"]: r for r in c.get("/knobs").json()["federation"]}
        for key, default in shipped.items():
            assert board[key]["default"] == default and board[key]["runtime_settable"] is True and board[key]["what"], key
        assert {k: c.get("/stores").json()[k] for k in shipped} == shipped
        r = c.post("/configure", json=want)
        assert r.status_code == 200 and r.json()["changed"] == want
        assert {k: c.get("/stores").json()[k] for k in want} == want
        assert c.post("/configure", json={"edge_words": 3}).json()["changed"] == {"edge_words": 1.0}


# -- the name does not count twice (edge_words_other, 8 Dec 2026) -----------------------------
# A question that says a project's name lets in every row tagged with it, and on a short
# question that one word is already the share. With edge_words_other the words of the name a
# row was found by are left out, and it must hold the share of what is left.

def test_the_name_a_row_was_found_by_is_not_part_of_the_share():
    plain = _edges(_fed(Canned(), edge_words=0.25))
    assert [e.id for e in plain] == ["e0", "n0", "e1"], "the gate holds 'garden' and nothing else of the question: a quarter"
    t = Canned()
    edges = _edges(_fed(t, edge_words=0.25, edge_words_other=True))
    assert [e.id for e in edges] == ["e1", "n0"], \
        "found by 'garden', the gate holds none of tomatoes, need, sun; found by 'tomatoes', the pot holds none of garden, need, sun"
    assert [e.metadata["words_held"] for e in edges] == [1.0, 1.0], "the share it says is of the other words"


def test_a_question_that_says_only_the_name_still_gets_its_rows():
    edges = _edges(_fed(Canned(), edge_words=0.25, edge_words_other=True), "garden")
    assert [e.id for e in edges if e.store == "mem"] == ["e0", "e1"], \
        "nothing is left to hold a row to, so the name stands (the third seat went to a fact)"
    assert all("words_held" not in e.metadata for e in edges if e.store == "mem"), "and nothing was measured, so nothing is said"
    assert [e.id for e in edges if e.store == "loci"] == ["n0"], "a fact found by 'tomatoes' is still held to 'garden'"


def test_the_other_words_knob_is_read_set_live_and_on_the_board(tmp_path):
    from fastapi.testclient import TestClient
    from seren_corpus_callosum.app import create_app
    from seren_corpus_callosum.config import load_config
    assert FederationConfig().edge_words_other is False and FederationConfig.from_dict({"edge_words_other": True}).edge_words_other is True
    app = create_app(load_config(str(tmp_path / "nope.yaml")))
    with TestClient(app) as c:
        board = {r["key"]: r for r in c.get("/knobs").json()["federation"]}
        assert board["edge_words_other"]["default"] is False and board["edge_words_other"]["what"]
        assert c.get("/stores").json()["edge_words_other"] is False
        assert c.post("/configure", json={"edge_words_other": True}).json()["changed"] == {"edge_words_other": True}
        assert c.get("/stores").json()["edge_words_other"] is True
