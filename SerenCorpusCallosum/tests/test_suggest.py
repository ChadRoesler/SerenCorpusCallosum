"""
Where to look next, said with the answer (seren_corpus_callosum.suggest).

Pinned:
- an ordinary packet suggests nothing: a hint comes from something this call
  saw, never from a guess
- one shape per observation: a store that did not answer, a fact marked to
  recheck, a core at odds with a fact, a row that was replaced, a question
  that was a fact's own name, a core with more behind it than came along, a
  core that replaced an earlier one, and nothing found at all
- most pressing first, and never more than a few
- it rides on the HTTP route and the MCP tool alike, built from the real fan
"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from seren_corpus_callosum.federation import Federation  # noqa: E402
from seren_corpus_callosum.suggest import LIMIT, suggest  # noqa: E402

from test_honest_fan import LOCI_RESP, MEM_RESP, RecordingTransport, _fed_cfg  # noqa: E402

KINDS = {"mem": "memory", "loci": "loci"}


def core(i, satellites=0, **sur):
    return {"store": "mem", "id": i, "metadata": {"kind": "core", "tier": "long",
                                                  "surroundings": {"satellites": satellites, "supersedes": None,
                                                                   "superseded_by": None, **sur}}}


def fact(key, project="house", **meta):
    return {"store": "loci", "id": f"f-{key}", "metadata": {"project": project, "key": key, **meta}}


def edge(i, of, source="satellite-edge"):
    return {"store": "mem", "id": i, "metadata": {"source": source, "edge_of": of, "kind": "satellite"}}


def tools(got):
    return [x["tool"] for x in got]


def test_an_ordinary_packet_suggests_nothing():
    hits = [core("c1", satellites=2), fact("door"), edge("s1", "c1"), edge("s2", "c1"),
            {"store": "mem", "id": "f1", "metadata": {"tier": "short"}}]
    assert suggest("is the door green", hits, [], KINDS) == []


def test_a_store_that_did_not_answer_makes_the_packet_one_sided_and_says_which_side():
    got = suggest("the door", [fact("door")], [("mem", "timeout after 5.0s")], KINDS)
    assert got == [{"tool": "recall", "args": {"query": "the door"},
                    "why": "mem did not answer (timeout after 5.0s): this packet holds no episodic memory. "
                           "Ask it directly once it is back."}]
    (other,) = suggest("the door", [core("c1")], [("loci", "ConnectionError: refused")], KINDS)
    assert other["tool"] == "search_loci" and "holds no facts" in other["why"]
    assert suggest("the door", [core("c1")], [("elsewhere", "down")], {"elsewhere": "SomeAdapter"}) == [], \
        "a store of a kind this package does not know has no tool to name"


def test_a_fact_marked_to_recheck_is_said_on_the_way_out():
    (got,) = suggest("the door", [fact("door", recheck=True), fact("gate")], [], KINDS)
    assert got["tool"] == "facts_to_recheck" and "house/door is marked to recheck" in got["why"]


def test_a_core_at_odds_with_a_fact_is_said():
    hits = [core("c1abcdef99", at_odds=[{"with": "loci:house/door", "said": "red since Tuesday"}])]
    (got,) = suggest("the door", hits, [], KINDS)
    assert got["tool"] == "cores_at_odds" and "c1abcdef" in got["why"] and "loci:house/door" in got["why"]


def test_a_row_that_was_replaced_points_at_what_replaced_it():
    (got,) = suggest("the door", [core("old1", superseded_by="new1")], [], KINDS)
    assert got == {"tool": "get_memory", "args": {"memory_id": "new1"},
                   "why": "old1 was replaced: this is the core that replaced it."}


@pytest.mark.parametrize("asked", ["gateway-port", "gateway port", "house/gateway-port", "Gateway_Port"])
def test_a_question_that_is_a_facts_own_name_gets_the_exact_road(asked):
    (got,) = suggest(asked, [fact("gateway-port"), fact("gateway-owner")], [], KINDS)
    assert got["tool"] == "get_fact" and got["args"] == {"project": "house", "key": "gateway-port"}
    assert suggest("what port does the gateway use", [fact("gateway-port")], [], KINDS) == [], "a question is not a name"


def test_a_core_with_more_behind_it_than_came_along():
    hits = [core("c1", satellites=9), edge("s1", "c1"), edge("s2", "c1"), core("c2", satellites=40)]
    (got,) = suggest("the dream", hits, [], KINDS)
    assert got["tool"] == "get_satellites" and got["args"] == {"core_id": "c1"}, "the best-ranked such core, once"
    assert "9 episodes stand behind" in got["why"] and "2 came with this packet" in got["why"]
    assert suggest("the dream", [core("c1", satellites=4), edge("s1", "c1"), edge("s2", "c1")], [], KINDS) == [], \
        "two short of the whole story is not worth a second call"


def test_a_core_that_replaced_an_earlier_one_whose_words_did_not_come_along():
    (got,) = suggest("the dream", [core("c1", supersedes="old1")], [], KINDS)
    assert got["tool"] == "get_memory" and got["args"] == {"memory_id": "old1"}
    came = [core("c1", supersedes="old1"), edge("old1", "c1", source="supersedes-edge")]
    assert suggest("the dream", came, [], KINDS) == [], "it rode with the packet: nothing to fetch"


def test_a_row_that_keeps_pictures_says_how_to_see_them():
    """The Callosum hands back a picture's pointer and serves no bytes (the card
    of 19 Oct 2026): the store's own tool opens it, so the hint names that."""
    seen = {"store": "mem", "id": "m1", "metadata": {"tier": "long", "eidetic": [{"digest": "a"}, {"digest": "b"}]}}
    (got,) = suggest("the portrait", [seen, core("c1")], [], KINDS)
    assert got == {"tool": "look_at_memory", "args": {"memory_id": "m1"}, "why": "this memory keeps 2 pictures: this shows them."}
    (fig,) = suggest("the lifecycle drawing", [fact("docket-design", figures=1)], [], KINDS)
    assert fig["tool"] == "look_at_fact" and fig["args"] == {"project": "house", "key": "docket-design"}
    assert "cites 1 figure:" in fig["why"]
    assert suggest("the portrait", [fact("door", figures=0), {"store": "mem", "id": "m2", "metadata": {"eidetic": []}}],
                   [], KINDS) == []


def test_nothing_found_anywhere_says_how_to_ask_again():
    (got,) = suggest("zxqv", [], [], KINDS)
    assert got["tool"] == "search" and "the words it would have been written in" in got["why"]
    assert tools(suggest("zxqv", [], [("mem", "down")], KINDS)) == ["recall"], \
        "with a store down, 'nothing found' is not known"


def test_most_pressing_first_and_never_more_than_a_few():
    hits = [fact("door", recheck=True), fact("gate", recheck=True),
            core("c1", satellites=30, supersedes="old1", at_odds=[{"with": "loci:house/door"}]),
            core("c2", superseded_by="c9")]
    got = suggest("door", hits, [("mem", "down"), ("loci", "down")], KINDS)
    assert len(got) == LIMIT
    assert tools(got) == ["recall", "search_loci", "facts_to_recheck", "cores_at_odds"]
    assert tools(suggest("door", hits, [], KINDS)) == ["facts_to_recheck", "cores_at_odds", "get_memory", "get_fact"]
    assert len({(x["tool"], str(x["args"])) for x in got}) == len(got), "nothing is said twice"


# ── through the real fan ─────────────────────────────────────────────────────

def _client(transport):
    from fastapi.testclient import TestClient
    from seren_corpus_callosum.app import create_app
    from test_honest_fan import _app_cfg
    return TestClient(create_app(config=_app_cfg(_fed_cfg()), transport=transport))


def test_the_route_carries_it_built_from_what_the_fan_saw():
    loci = {"finder": "hybrid", "hits": [{**LOCI_RESP["hits"][0], "recheck": [{"by": "memory", "ref": "m1"}]}]}
    with _client(RecordingTransport({"http://mem/search": MEM_RESP, "http://loci/search": loci})) as c:
        got = c.post("/search", json={"query": "q"}).json()
    # the canned core c1 replaced old1, and its three episodes used up the room old1's words would have had
    assert [x["tool"] for x in got["suggest"]] == ["facts_to_recheck", "get_memory"]
    assert "*/k1 is marked to recheck" in got["suggest"][0]["why"]
    assert got["suggest"][1]["args"] == {"memory_id": "old1"}
    fact_row = next(h for h in got["hits"] if h["store"] == "loci")
    assert fact_row["metadata"]["recheck"] is True, "and the row says so itself"


def test_a_failed_store_is_suggested_on_the_route_and_the_tool():
    t = RecordingTransport({"http://mem/search": ConnectionError("refused"), "http://loci/search": LOCI_RESP})
    with _client(t) as c:
        got = c.post("/search", json={"query": "the door"}).json()
    assert [x["tool"] for x in got["suggest"]] == ["recall"] and got["suggest"][0]["args"] == {"query": "the door"}

    pytest.importorskip("mcp")
    from seren_corpus_callosum.mcp.tools import SccToolImpl
    fed = Federation(_fed_cfg(), RecordingTransport({"http://mem/search": ConnectionError("refused"),
                                                     "http://loci/search": LOCI_RESP}))
    out = asyncio.run(SccToolImpl(fed).search("the door"))
    assert [x["tool"] for x in out["suggest"]] == ["recall"]


def test_an_ordinary_search_through_the_fan_suggests_nothing():
    plain = {"hits": [{**h, "surroundings": {**h["surroundings"], "supersedes": None, "supersedes_entry": None}}
                      if "surroundings" in h else h for h in MEM_RESP["hits"]]}
    with _client(RecordingTransport({"http://mem/search": plain, "http://loci/search": LOCI_RESP})) as c:
        got = c.post("/search", json={"query": "q"}).json()
    assert got["suggest"] == [], got["suggest"]
