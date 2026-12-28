"""
seren_corpus_callosum.models.schemas
════════════════════════════════════════════════════════════════════════

The HTTP contract for the callosum's /search. Request mirrors the family's
shape ({query, n_results}); the response is one merged, ranked list where
every hit carries full provenance - which store it came from, its rank there,
and both the cross-store RRF score and the within-store relevance - so the
merge is explainable, not a black box. `stores_searched` + `skipped` tell you
which hemispheres actually answered this turn.
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    query: str
    # None -> use the federation's configured default n_results.
    n_results: Optional[int] = None
    # A PAGE, not a list: pack the packet to this many estimated tokens (four
    # characters each, counted on the text a row puts in front of the reader)
    # instead of trimming it to a row count; the edges and hop hits are packed
    # into what is left of the page. None -> the federation's default budget,
    # which is none unless configured. n_results beside a budget still caps rows.
    budget_tokens: Optional[int] = Field(default=None, ge=1)


class StoreCreate(BaseModel):
    """Body for POST /stores - add a store to the runtime overlay (and the live
    fan). type must be a known adapter type; name must be unique."""

    name: str
    type: str
    url: str
    weight: float = 1.0
    floor: float = 0.0
    # Optional bearer the store requires (the password-box value). The handler
    # routes it to the OS keychain when one exists (overlay keeps only a
    # token_keyring POINTER), or inline in the overlay as a plaintext escape
    # hatch on a node with no keychain. Never echoed back by GET /stores.
    token: Optional[str] = None


class FusedHitOut(BaseModel):
    """One merged hit with its provenance laid bare."""

    store: str                              # which configured store served it
    id: str                                 # the store-native id
    content: str                            # the surfaced text
    score: float                            # cross-store RRF score (the merge ranking key)
    store_rank: int                         # 1-based rank within its origin store
    base_relevance: float                   # within-store relevance (the floor signal)
    native_score: Optional[float] = None    # the store's own score (tier-weighted, etc.) - display
    raw_distance: Optional[float] = None     # raw cosine distance if the store exposed it - display
    metadata: dict[str, Any] = Field(default_factory=dict)


class ConfigureRequest(BaseModel):
    """Body for POST /configure - dynamically tune federation parameters.

    All fields are optional; only supplied fields are changed.  Per-store
    overrides live in the ``stores`` list.
    """

    # Federation-level knobs
    k: Optional[int] = None
    fusion_mode: Optional[str] = None
    authority_margin: Optional[float] = None   # removed 7 Nov 2026: still accepted so an old caller gets a note, not a 422
    min_per_store: Optional[int] = None
    edges_enabled: Optional[bool] = None
    edge_budget: Optional[int] = None
    satellite_edges_enabled: Optional[bool] = None
    satellite_budget: Optional[int] = None
    # Satellites get room on a page (24 Nov 2026): the share of a page they may
    # take (0 = fit in what is left), the top-N cores that may bring them (0 =
    # all), how many Memory is asked for per core, and "recent" or "match".
    satellite_share: Optional[float] = None
    satellite_share_from: Optional[int] = None    # pages of this many tokens or fewer get no share
    satellite_share_full: Optional[int] = None    # pages of this many or more get all of it; a straight line between
    satellite_top: Optional[int] = None
    satellites_per_core: Optional[int] = None
    satellite_order: Optional[str] = None
    name_budget: Optional[int] = None
    edge_rows: Optional[str] = None           # "all" | "subject": which rows the topic edges radiate from
    name_share: Optional[float] = None        # share of rows past which a name is "on everything". 1.0 = never
    edge_order: Optional[str] = None          # "count" | "rarity": how the stores rank what a tag lookup finds
    edge_witness: Optional[bool] = None       # hold a fact found on one word of its key to a second witness
    witness_share: Optional[float] = None     # how much of a chamber's or key's own words names it (0..1)
    name_near: Optional[float] = None         # spreads inside a store's usual at which nearness vouches
    name_strong: Optional[float] = None       # spreads inside its store's usual at which a fact asks by name unshared
    edge_said: Optional[bool] = None          # topic and name edges follow only a name the question said
    edge_words: Optional[float] = None        # share of the question's words a row must hold to ride as one (0..1)
    edge_words_other: Optional[bool] = None   # count that share without the name the row was found by
    learns: Optional[bool] = None             # false: the habit and the names tally stay as they are
    citation_edges_enabled: Optional[bool] = None
    citation_budget: Optional[int] = None
    citation_top: Optional[int] = None
    n_results: Optional[int] = None
    fetch_multiplier: Optional[int] = None
    per_store_timeout_s: Optional[float] = None
    # The default page size for searches that bring no budget_tokens of their
    # own; 0 clears it (back to the n_results packet).
    budget_tokens: Optional[int] = None

    # MULTI-HOP retrieval. hops=1 (default) is a single pass and costs nothing;
    # hops=2 runs a second round against a query EXPANDED with round-1 hit text,
    # so the fan can reach a document that shares no term with the original
    # query. This is a RETRIEVAL capability, not a fusion setting: no amount of
    # rrf_k / floor / weight can add a document the stores never returned.
    hops: Optional[int] = None
    hop_terms: Optional[int] = None
    hop_budget: Optional[int] = None

    # Per-store weight/floor overrides
    stores: Optional[list[dict[str, Any]]] = None


class SkippedStore(BaseModel):
    """A store that couldn't be bound at build time (e.g. unknown type)."""

    name: str
    reason: str


class FailedStore(BaseModel):
    """A store that was fanned this call and did not answer: a timeout, a
    refused connection, a 4xx/5xx. Its hits are missing from the packet, and
    that is a different fact from 'it had nothing to say'."""

    name: str
    reason: str


class Suggestion(BaseModel):
    """One place to look next, built only from what this search saw (suggest.py)."""
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    why: str


class SearchResponse(BaseModel):
    query: str
    hits: list[FusedHitOut]
    budget_tokens: Optional[int] = None     # the page size this packet was packed to, if any
    tokens: int = 0                         # the packet's estimated cost to the reader
    stores_searched: list[str]              # the stores that ANSWERED this call (empty is an answer)
    failed: list[FailedStore] = Field(default_factory=list)   # fanned, did not answer, and why
    skipped: list[SkippedStore] = Field(default_factory=list)  # never bound (config error)
    suggest: list[Suggestion] = Field(default_factory=list)   # where to look next, from what this call saw; usually empty
