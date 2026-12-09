"""
seren_corpus_callosum.routes.learned
═══════════════════════════════════════════════════════════════════════

What this Callosum has learned from its own traffic, to read and to hand on.

    GET  /learned   each store's habit (its recent best-hit distances, and the
                    embedder they were learned under) and the rows of the
                    names tally
    POST /learned   take a habit and a tally learned somewhere else

WHY (8 Dec 2026). A habit decides which rows a store sets aside and which
facts sit near enough to ask by their name, and it is learned from the
questions a Callosum is asked (fit.py). A copy of a house, stood up to try a
setting on, starts with none: its stores are copies and its Callosum is new.
So every test of a house began cold, sat idle for the first WARM questions,
and then judged the house by a habit learned from the test's own questions,
which are better put than the ones a person asks in the middle of work. The
copy was never quite the house.

This is the hand-over. GET says what was learned, by store, with each store's
kind so a reader can tell which is which under another name; POST takes it,
under the names THIS Callosum knows its stores by.

A habit is a run of distances, in the units of the embedder its store runs.
One learned under another embedder would judge by the wrong yardstick, so a
store's habit is refused when it names an embedder that is not the one this
Callosum's store says it runs. With no embedder named on either side there is
nothing to compare, and it is taken: the sender knows where it came from.

What is taken REPLACES what was there for that store (and for the tally),
unless told to add. It is saved like anything else learned here, so it is
still there after a restart.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from ..learned import SHAPE, store_urls

router = APIRouter(tags=["learned"])


def same_embedder(a, b) -> bool:
    """Whether two names are one model. A store names its embedder the way it
    was given it: by its hub name ('sentence-transformers/all-MiniLM-L6-v2')
    where it is downloaded, by a folder ('/opt/models/all-MiniLM-L6-v2') where
    it is shipped inside an image. The first hand-over between a house and its
    copy was refused on exactly that, for the store whose habit mattered most.
    So the names are compared by their last part, without regard to case. Two
    different models that share a last part would pass; that is a narrower
    door than a copy that silently starts cold."""
    last = lambda s: str(s).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].strip().lower()   # noqa: E731
    return last(a) == last(b)


@router.get("/learned")
async def read_learned(request: Request) -> dict:
    fed = request.app.state.federation
    keeper = getattr(request.app.state, "learned", None)
    kinds = {s.name: s.type for s in request.app.state.config.federation.stores}
    usual = fed.fit.usual()
    return {
        "shape": SHAPE,
        "fit": {name: {"type": kinds.get(name), "embedder": (keeper.embedders.get(name) if keeper else None),
                       "bests": bests, **{k: usual.get(name, {}).get(k) for k in ("asked", "warm", "usual", "spread")}}
                for name, bests in fed.fit.bests().items()},
        "names": {"rows": fed.names.rows()},
    }


@router.post("/learned")
async def take_learned(request: Request, body: dict = Body(...)) -> dict:
    fed = request.app.state.federation
    keeper = getattr(request.app.state, "learned", None)
    fit = body.get("fit") or {}
    names = body.get("names")
    replace = body.get("replace", True) is not False
    if not isinstance(fit, dict) or (names is not None and not isinstance(names, dict)):
        raise HTTPException(422, "send {fit: {store: {bests: [...], embedder?}}, names?: {rows: [[...]]}, replace?: true}")
    bound = set(fed.store_names)
    loaded: dict[str, Any] = {}
    skipped: dict[str, str] = {}
    for name, entry in fit.items():
        if name not in bound:
            skipped[name] = "no store by that name here"
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("bests"), list):
            skipped[name] = "no list of bests"
            continue
        theirs, mine = entry.get("embedder"), (keeper.embedders.get(name) if keeper else None)
        if theirs and mine and not same_embedder(theirs, mine):
            skipped[name] = f"learned under {theirs}; this store runs {mine}, and distances are in the embedder's own units"
            continue
        try:
            bests = [float(b) for b in entry["bests"]]
        except (TypeError, ValueError):
            skipped[name] = "bests must be numbers"
            continue
        if replace:
            fed.fit.forget(name)
        fed.fit.seed(name, bests)
        loaded[name] = fed.fit.usual().get(name, {"asked": 0})
    rows_taken = None
    if names is not None:
        rows = [[str(n) for n in row] for row in (names.get("rows") or []) if isinstance(row, list)]
        if replace:
            fed.names.forget()
        fed.names.note(rows)
        rows_taken = len(rows)
    if keeper is not None and keeper.enabled:
        keeper.save(fed, store_urls(request.app.state.config))
    return {"ok": True, "loaded": loaded, "skipped": skipped, "names_rows": rows_taken, "replaced": replace}
