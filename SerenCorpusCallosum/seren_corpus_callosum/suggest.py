"""
seren_corpus_callosum.suggest
════════════════════════════════════════════════════════════════════════

Where to look next, said with the answer (28 Dec 2026; the design is from
30 Sept 2026).

A search already sees more than it says: which store did not answer, how many
episodes stand behind a core and how few of them came along, that a core
replaced an earlier one, that a fact is waiting to be looked at again, that
the question was a fact's own name. The reader then makes a second call just
in case, or does not and never knows there was a story behind the row. So
every answer carries a short `suggest` list: a tool, its arguments, and why.

THE ONE RULE. Each item is built only from something observed in THIS call,
never from a guess about what the reader might want. A store that failed is
an observation; "you might also like" is not. Nothing observed, nothing said:
an empty list is the usual answer and the right one.

It names the stores' own tools (recall, get_satellites, get_memory,
cores_at_odds, look_at_memory on a memory store; get_fact, search_loci,
facts_to_recheck, look_at_fact on a fact store), which is what a reader holding this Callosum's `search` holds
beside it. It changes no ranking and costs no call: everything here is read
off the packet already in hand.
"""
from __future__ import annotations

import re
from typing import Any, Optional

LIMIT = 4                 # a hint is short, or it is a second packet
SATELLITES_WORTH_SAYING = 3


def _fold(text: Any) -> str:
    return re.sub(r"[\s_.\-/]+", "", str(text or "")).casefold()


def _is_core(hit: dict[str, Any]) -> bool:
    meta = hit.get("metadata") or {}
    return isinstance(meta.get("surroundings"), dict) and meta.get("source") not in ("satellite-edge", "supersedes-edge")


def suggest(query: str, hits: list[dict[str, Any]], failed: Optional[list[tuple[str, str]]] = None,
            kinds: Optional[dict[str, str]] = None, limit: int = LIMIT) -> list[dict[str, Any]]:
    """The drill-downs this packet points at, most pressing first, at most
    `limit`. `hits` are the packet's rows as they are sent ({store, id,
    metadata}); `failed` the stores that did not answer, with why; `kinds`
    each store's kind ("memory", "loci") by name."""
    kinds = kinds or {}
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def say(tool: str, args: dict[str, Any], why: str) -> None:
        key = (tool, repr(sorted(args.items())))
        if key not in seen:
            seen.add(key)
            out.append({"tool": tool, "args": args, "why": why})

    # 1. a store that did not answer: the packet is one-sided, and says so
    for name, reason in failed or []:
        kind = kinds.get(name)
        why = f"{name} did not answer ({str(reason)[:80]})"
        if kind == "memory":
            say("recall", {"query": query}, f"{why}: this packet holds no episodic memory. Ask it directly once it is back.")
        elif kind == "loci":
            say("search_loci", {"query": query}, f"{why}: this packet holds no facts. Ask it directly once it is back.")

    ranked = [h for h in hits if (h.get("metadata") or {}).get("source") not in
              ("satellite-edge", "supersedes-edge", "topic-edge", "name-edge", "citation-edge")]

    # 2. a fact somebody has said may no longer hold
    for h in ranked:
        meta = h.get("metadata") or {}
        if meta.get("recheck") and meta.get("key"):
            say("facts_to_recheck", {},
                f"{meta.get('project') or '*'}/{meta['key']} is marked to recheck: something it rests on changed, or a "
                "newer memory disagrees with it. Read it as possibly behind.")

    # 3. a core a check found saying something different from a fact
    for h in ranked:
        sur = (h.get("metadata") or {}).get("surroundings")
        odds = sur.get("at_odds") if isinstance(sur, dict) else None
        if odds:
            first = odds[0] if isinstance(odds, list) and odds and isinstance(odds[0], dict) else {}
            where = f" from {first['with']}" if first.get("with") else ""
            say("cores_at_odds", {}, f"core {str(h.get('id'))[:8]} is marked as saying something different{where}; "
                                     "nobody has settled which of the two is right.")

    # 4. a row that is history: something replaced it
    for h in ranked:
        meta = h.get("metadata") or {}
        sur = meta.get("surroundings") if isinstance(meta.get("surroundings"), dict) else {}
        newer = meta.get("superseded_by") or sur.get("superseded_by")
        if newer:
            say("get_memory", {"memory_id": str(newer)},
                f"{str(h.get('id'))[:8]} was replaced: this is the core that replaced it.")

    # 5. the question was a fact's own name: exact is cheaper than a search
    asked = _fold(query)
    for h in ranked:
        meta = h.get("metadata") or {}
        key = meta.get("key")
        if not key or not asked:
            continue
        if asked in (_fold(key), _fold(f"{meta.get('project') or ''}/{key}")):
            say("get_fact", {"project": meta.get("project") or "*", "key": key},
                "the question is this fact's own name: get_fact answers exactly, with no ranking and for fewer tokens.")
            break

    # 6. a core with more behind it than came along
    came: dict[str, int] = {}
    for h in hits:
        meta = h.get("metadata") or {}
        if meta.get("source") == "satellite-edge" and meta.get("edge_of"):
            came[str(meta["edge_of"])] = came.get(str(meta["edge_of"]), 0) + 1
    for h in ranked:
        if not _is_core(h):
            continue
        sur = h["metadata"]["surroundings"]
        try:
            behind = int(sur.get("satellites") or 0)
        except (TypeError, ValueError):
            behind = 0
        shown = came.get(str(h.get("id")), 0)
        if behind - shown >= SATELLITES_WORTH_SAYING:
            say("get_satellites", {"core_id": str(h.get("id"))},
                f"{behind} episodes stand behind core {str(h.get('id'))[:8]} and {shown} came with this packet: "
                "the rest are the story behind it.")
            break                                           # the best-ranked such core; the others can be asked the same way

    # 7. a row that keeps pictures: the packet carries their pointers, and
    #    this is the tool that opens them (the Callosum itself serves no bytes)
    for h in ranked:
        meta = h.get("metadata") or {}
        kept = meta.get("eidetic")
        if isinstance(kept, list) and kept:
            say("look_at_memory", {"memory_id": str(h.get("id"))},
                f"this memory keeps {len(kept)} picture{'' if len(kept) == 1 else 's'}: this shows them.")
            break
        try:
            figures = int(meta.get("figures") or 0)
        except (TypeError, ValueError):
            figures = 0
        if figures and meta.get("key"):
            say("look_at_fact", {"project": meta.get("project") or "*", "key": meta["key"]},
                f"this fact cites {figures} figure{'' if figures == 1 else 's'}: this shows them.")
            break

    # 8. a core that replaced an earlier one, whose wording is kept
    for h in ranked:
        sur = (h.get("metadata") or {}).get("surroundings")
        older = sur.get("supersedes") if isinstance(sur, dict) else None
        if older and not any((x.get("metadata") or {}).get("source") == "supersedes-edge"
                             and (x.get("metadata") or {}).get("edge_of") == h.get("id") for x in hits):
            say("get_memory", {"memory_id": str(older)},
                f"core {str(h.get('id'))[:8]} replaced an earlier one, which is kept: what it used to say.")
            break

    # 9. nothing came near, and every store answered
    if not ranked and not (failed or []):
        say("search", {"query": query},
            "nothing in any store came near this. Ask again in the words it would have been written in: a name, "
            "a date, a key.")
    return out[: max(0, int(limit))]
