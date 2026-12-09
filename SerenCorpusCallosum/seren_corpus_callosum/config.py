"""
seren_corpus_callosum.config
════════════════════════════════════════════════════════════════════════

What stores SCC fans across, and the knobs for how it merges them. Open
schema, lenient parse, Nano-floor defaults at the call site - same shape as
McpConfig in SerenMcpServer, on purpose: a missing or half-written config
should degrade to something sensible, never crash the fan.

THE GIFT, IN CONFIG FORM:
    Adding a memory store is a `stores:` entry. Because SerenMemory is a
    protocol, every SerenMemory-speaking instance uses the same adapter
    type ("seren_memory") - so "spin me up a dedicated memory for XYZ and
    fan it in" is literally:

        stores:
          - name: xyz
            type: seren_memory
            url: http://localhost:7430

    No new code. That's the whole point of this file.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .fusion import _VALID_FUSION_MODES
from .overlay import load_overlay, overlay_path_for
from .learned import default_state_path

# The shared server/tls config blocks - ONE definition for the whole family.
# SCC is dataclass-based, so (unlike pydantic Loci) it adopts these DIRECTLY:
# its old local ServerConfig/TlsConfig were the same shape, so they ARE these
# now. SCC gains the bearer-token pointers (env/keyring) + resolve_bearer free,
# and stays pydantic-free (the engine import path stays light).
from seren_meninges import ServerConfig, TlsConfig

from .names import clamp_share  # noqa: E402 - names.py imports nothing from this package

log = logging.getLogger("seren_corpus_callosum.config")


# Nano-floor defaults. Tunable, but these just-work on cheap hardware.
_DEFAULT_K = 60                 # RRF damping constant (canonical)
_DEFAULT_N_RESULTS = 10         # merged hits returned by default
_DEFAULT_FETCH_MULTIPLIER = 2   # over-fetch per store so the merge has candidates
_DEFAULT_TIMEOUT_S = 5.0        # per-store call timeout - a slow store degrades, never blocks
_DEFAULT_WEIGHT = 1.0           # equal cross-store trust until told otherwise
_DEFAULT_FLOOR = 0.0            # 0 = trust the store's own ordering; raise to ~0.3 if noisy
_DEFAULT_FUSION_MODE = "rrf"    # rank-only RRF; "rrf_pct" / "percentile" are the N-store common-currency modes
_DEFAULT_MIN_PER_STORE = 1      # diversity floor: seats each contributing store keeps through the trim; 0 disables
_DEFAULT_EDGES_ENABLED = True   # append topic-association edges to the packet after the fan; False = pure vector
_DEFAULT_EDGE_BUDGET = 3        # max association edges appended (a small, bounded addendum on top of n_results)
_DEFAULT_SATELLITE_EDGES = True  # a core hit brings its newest satellites and the core it superseded along
_DEFAULT_SATELLITE_BUDGET = 3    # max satellite / superseded entries appended (round-robin across the packet's cores)
# Satellite room on a page, as measured 1 Dec 2026 on two sets (533 questions) at
# 250 / 500 / 1,000 / 4,000 tokens, answer on the page: the settings before this
# (share 0: three for the whole packet) 382 / 426 / 452 / 472; these 382 / 430 /
# 462 / 486. No page size and neither set scored under what it had before, and
# a search cut at rows hands over the same packet on all 584 questions asked.
_DEFAULT_SATELLITE_SHARE = 0.25  # the share of a PAGE satellites may take, room made for them; 0 = they fit in what the page has left (the default before 1 Dec 2026)
_DEFAULT_SATELLITE_SHARE_FROM = 250   # pages of this many tokens or fewer get no share: they are packed as at share 0 (0 = no such line)
_DEFAULT_SATELLITE_SHARE_FULL = 750   # pages of this many tokens or more get the whole share; between the two it grows in a straight line (0 = the whole share at every size)
_DEFAULT_SATELLITE_TOP = 5       # only the top N cores of the packet bring satellites; 0 = every core may (which cost core and epithet questions)
_DEFAULT_SATELLITES_PER_CORE = 5  # how many satellites Memory is asked to hand over per core (3 before 1 Dec 2026)
_DEFAULT_SATELLITE_ORDER = "recent"  # which satellites: "recent" (newest) or "match" (the ones the question matched)
_VALID_SATELLITE_ORDERS = ("recent", "match")
_DEFAULT_NAME_BUDGET = 0         # episodes a fact may bring by its NAME (project, key) from the stores that keep topics. 0 = none
_DEFAULT_NAME_SHARE = 0.15       # a name on more than this share of recent rows is "on everything" and is not asked. 1.0 = never
_DEFAULT_EDGE_ORDER = "count"    # how the stores rank what a tag lookup finds: "count" (shipped) or "rarity"
_VALID_EDGE_ORDERS = ("count", "rarity")
_DEFAULT_EDGE_WITNESS = False    # hold a fact (or an episode) found on ONE word of a key to a second witness
_DEFAULT_WITNESS_SHARE = 0.5     # how much of a chamber's or key's own words it takes to name it
_DEFAULT_NAME_NEAR = 0.0         # spreads inside a store's usual best at which nearness vouches (fit.py)
_DEFAULT_EDGE_SAID = False       # topic and name edges follow only a name the question said
_DEFAULT_EDGE_WORDS = 0.0        # and ride only if the row holds this share of the question's words (0: any)
_DEFAULT_EDGE_WORDS_OTHER = False   # count that share over the words that are not the name the row was found by
_DEFAULT_LEARNS = True           # the habit and the names tally learn from the questions asked; false freezes them
_DEFAULT_NAME_STRONG = 1.0       # spreads inside its store's usual at which a fact may ask by name with nothing shared
_DEFAULT_EDGE_ROWS = "all"       # which rows the topic edges radiate from: "all", or "subject" (only rows on the subject)
_VALID_EDGE_ROWS = ("all", "subject")
_MAX_SATELLITE_SHARE = 0.5       # rows keep at least half a page: past that it is more footnote than answer
_DEFAULT_CITATION_EDGES = True   # a fact hit brings the facts it rests on (Loci citations). On like the satellites, since 24 Nov 2026 once it was measured
_DEFAULT_CITATION_BUDGET = 3     # max cited facts appended (round-robin across the packet's facts)
_DEFAULT_CITATION_TOP = 5        # only the top N facts of the packet bring their reasons; 0 = every fact may. Measured 24 Nov 2026 (Vellmarch, 44 skyway questions): top 5 found every answer the walk can; no gate cost the epithet set two questions on a 4k page
_DEFAULT_HOPS = 1               # retrieval ROUNDS. 1 = single pass (today). 2 = one hop. Nano pays nothing at 1.
_DEFAULT_HOP_TERMS = 4          # bridge terms lifted from round-1 to query round-2 (cheap: no LLM in the loop)
_DEFAULT_HOP_BUDGET = 5         # max hop hits appended (bounded addendum, like edges - never competes for the n_results slots)
_DEFAULT_BUDGET_TOKENS = None   # default page size in estimated tokens; None = the n_results packet (a caller's budget_tokens always wins)


def _as_float(v: Any, default: float, lo: Optional[float] = None, hi: Optional[float] = None) -> float:
    """A float knob: anything unreadable is the default; held to lo..hi when given."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    if v != v:                       # NaN
        return default
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


def share_for_page(share: float, budget: int, start: int = 0, full: int = 0) -> float:
    """The share of a page of `budget` tokens that satellites may take: none
    at or under `start` tokens, the whole `share` at or over `full`, and a
    straight line between the two. With neither set, the whole share at every
    size. A `full` at or under `start` is a step at `start`.

    Why it grows with the page (1 Dec 2026): room made for satellites is room
    taken from the lowest rows, and a small page has none to spare. Measured
    on two sets at four sizes, a quarter of the page cost answers at 250
    tokens on both, split them at 500, and won on both from 1,000 up. Of the
    lines tried through this code, 250 to 750 was the one that scored under
    the old settings nowhere (250 to 1,000 gave a 500-token page too little:
    a twelfth, where an eighth is what pays)."""
    if share <= 0 or budget <= max(0, start):
        return 0.0
    if full <= start or budget >= full:
        return share
    return share * (budget - start) / (full - start)


def clamp_satellite_share(v: Any) -> float:
    """A share of a page, held to 0 .. one half. Anything unreadable is 0 (off)."""
    try:
        return min(_MAX_SATELLITE_SHARE, max(0.0, float(v)))
    except (TypeError, ValueError):
        return 0.0


@dataclass
class StoreConfig:
    """One store to fan into the merge."""

    name: str                       # provenance label + tie-break order key (must be unique)
    type: str                       # adapter registry key: "seren_memory" | "seren_loci"
    url: str                        # base URL of the store's HTTP API
    weight: float = _DEFAULT_WEIGHT  # RRF trust multiplier
    floor: float = _DEFAULT_FLOOR    # per-store base_relevance floor, applied pre-fusion
    enabled: bool = True             # flip off without deleting the entry
    managed: bool = False            # True = added via the UI (lives in the runtime overlay, removable from the UI)
    options: dict[str, Any] = field(default_factory=dict)  # adapter-specific extras (e.g. loci project scope)
    # per-store OUTBOUND auth: the bearer SCC presents to THIS store when it
    # fans. Same pointer pattern as ServerConfig (inline / env / keyring),
    # resolved by the shared meninges resolver - inbound/outbound symmetry.
    # "" everywhere = the store is open. The UI add-store flow writes either
    # token_keyring (secret in the OS keychain) or, on a node with no keychain,
    # token (inline plaintext escape hatch); hand-authored yaml can use any.
    token: str = ""              # inline literal (plaintext - no-keychain nodes)
    token_env: str = ""          # NAME of an env var holding the token
    token_keyring: str = ""      # "service/username" into the OS keychain (secure default)

    def resolve_token(self) -> str:
        """The bearer this store wants presented, or "" if it's open. Uses the
        shared meninges resolver - the SAME call the services use inbound, here
        pointed outbound (the use the resolver was explicitly built for)."""
        from seren_meninges import resolve_token as _resolve
        return _resolve(
            inline=self.token or None,
            keyring_ref=self.token_keyring or None,
            env_var=self.token_env or None,
        )

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "StoreConfig":
        # Lenient: name/type/url are required to mean anything; everything
        # else falls back to a Nano-floor default. We don't raise on extra
        # keys - open schema - we stash unknowns in options so adapters can
        # read them and we never lose operator intent.
        # The family spells the SAME three pointers `bearer_token*` on every
        # server block, so an operator writing a store entry by analogy writes
        # `bearer_token:` here too - and until 2026-09-23 that key was silently
        # filed under options, the store fanned with no Authorization header,
        # every call came back 401, and the search answered [] with the store
        # listed in stores_searched. Both spellings are the same pointer now.
        d = dict(d)
        for short, long_ in (("token", "bearer_token"), ("token_env", "bearer_token_env"),
                             ("token_keyring", "bearer_token_keyring")):
            if long_ in d and not d.get(short):
                d[short] = d.pop(long_)
            else:
                d.pop(long_, None)
        known = {"name", "type", "url", "weight", "floor", "enabled", "managed", "options",
                 "token", "token_env", "token_keyring"}
        extras = {k: v for k, v in d.items() if k not in known}
        opts = dict(d.get("options") or {})
        opts.update(extras)
        return cls(
            name=str(d["name"]),
            type=str(d["type"]),
            url=str(d["url"]).rstrip("/"),
            weight=float(d.get("weight", _DEFAULT_WEIGHT)),
            floor=float(d.get("floor", _DEFAULT_FLOOR)),
            enabled=bool(d.get("enabled", True)),
            managed=bool(d.get("managed", False)),
            options=opts,
            token=str(d.get("token", "") or ""),
            token_env=str(d.get("token_env", "") or ""),
            token_keyring=str(d.get("token_keyring", "") or ""),
        )


@dataclass
class FederationConfig:
    """The whole fan: which stores, and how to merge them."""

    stores: list[StoreConfig] = field(default_factory=list)
    k: int = _DEFAULT_K
    n_results: int = _DEFAULT_N_RESULTS
    fetch_multiplier: int = _DEFAULT_FETCH_MULTIPLIER
    per_store_timeout_s: float = _DEFAULT_TIMEOUT_S
    # How the merge ranks across stores. fusion_mode stays 'rrf' (rank-only,
    # embedder-agnostic) by default; 'percentile'/'rrf_pct' are the N-store
    # common-currency modes. (authority_margin, the confident-store promotion,
    # was removed 7 Nov 2026: it never changed a packet. A yaml that still
    # names it gets a warning and the key is ignored.)
    fusion_mode: str = _DEFAULT_FUSION_MODE
    # Diversity floor: each contributing store keeps at least this many of its
    # top hits through the n_results trim, so the packet stays a briefing (fact
    # AND scar), not all-one-class. 1 seats every answering store when n allows;
    # 0 disables (pure top-n). No-op for equal-weight stores (RRF already balances).
    min_per_store: int = _DEFAULT_MIN_PER_STORE
    # Topic-association edges: after the fan, surface a few entries that share a
    # topic TAG with the packet (EXACT-tag match, not vector similarity) - the
    # scar the wording buried. A small MARKED addendum (source='topic-edge'),
    # appended after the n_results packet, NOT competing for its slots.
    # edges_enabled off = pure vector fan; edge_budget 0 also disables.
    edges_enabled: bool = _DEFAULT_EDGES_ENABLED
    edge_budget: int = _DEFAULT_EDGE_BUDGET
    # CORE -> SATELLITE edges. Long-term in SerenMemory is a core and its
    # surroundings (settled 23 Sept 2026): recall returns cores, and each core
    # says how many satellites stand behind it and what it superseded. With
    # this on, the fan asks Memory for the surroundings inline and appends the
    # newest satellites (and the superseded core) of every core in the packet
    # as MARKED edges (source='satellite-edge' / 'supersedes-edge'), after the
    # ranked hits and before the topic edges. Costs Memory one long-tier read
    # per search and the callosum no extra round-trip; the budget is shared
    # round-robin across the packet's cores so one busy core cannot take it all.
    satellite_edges_enabled: bool = _DEFAULT_SATELLITE_EDGES
    satellite_budget: int = _DEFAULT_SATELLITE_BUDGET
    # SATELLITES GET ROOM ON A PAGE (24 Nov 2026), the treatment the reasons got
    # the same afternoon. satellite_budget is a COUNT, three for the whole
    # packet however big the page, and on a page those three had to fit in
    # what the rows left: on the Vellmarch ladder detail questions scored the
    # same at 1,000 and 4,000 tokens on every rung (0.62 / 0.62 at the base).
    # Design note: the budget is a count of results, not of tokens.
    #   satellite_share     the fraction of a page satellites may take. They are
    #                       picked FIRST and the lowest-ranked rows give way for
    #                       exactly what they cost; the count does not apply.
    #                       0 keeps the old behaviour. Capped at one half, and
    #                       satellites and reasons together never pass half a page.
    #   satellite_share_from / satellite_share_full
    #                       the share grows with the page (share_for_page):
    #                       none at or under _from tokens, where a page behaves
    #                       as it does at share 0; all of it at or over _full;
    #                       a straight line between. 0 and 0: all of it at
    #                       every size. The share only acts on a page: a search
    #                       cut at rows brings satellite_budget satellites.
    #   satellite_top       only the top N cores of the packet bring satellites
    #                       (a top-X, as citation_top). 0 = every core.
    #   satellites_per_core how many Memory is asked for per core (it sent 3).
    #   satellite_order     "recent": the newest. "match": the episodes that
    #                       matched the question, nearest first (Memory's
    #                       surroundings_by). An older Memory ignores both asks.
    # On a page with a share, an episode already riding ON its core's row (the
    # one it matched through) is not repeated as an edge.
    satellite_share: float = _DEFAULT_SATELLITE_SHARE
    satellite_share_from: int = _DEFAULT_SATELLITE_SHARE_FROM
    satellite_share_full: int = _DEFAULT_SATELLITE_SHARE_FULL
    satellite_top: int = _DEFAULT_SATELLITE_TOP
    satellites_per_core: int = _DEFAULT_SATELLITES_PER_CORE
    satellite_order: str = _DEFAULT_SATELLITE_ORDER
    # NAME edges (25 Nov 2026). The topic edges start from the packet's
    # MEMORIES: their tags are asked of the stores that keep topics. A fact
    # has no tag, but it has a name: its project and its key (a memory's
    # topics are the parallel to Loci's keys). With name_budget > 0 the names of
    # the packet's first facts are asked the same way, and up to this many
    # episodes tagged with them are appended, marked source='name-edge' with
    # edge_of naming the fact. Off by default: seen working on one real
    # memory, not yet measured on a benchmark, and it only finds anything
    # where topics name things.
    name_budget: int = _DEFAULT_NAME_BUDGET
    # WHICH ROWS RADIATE (26 Nov 2026). The topic edges ask the stores for
    # whatever carries the packet's tags, and the tags were every row's. When
    # a store's rows are off the subject, so are their tags, and the edges
    # are honest strangers: a question about the repos' licence asked four
    # unrelated tags off Memory's rows and brought three notes about none of
    # it; "how do I reach the vpn" asked 31 tags.
    # No witness can turn those away, the tags really do name those things.
    #   "all"      every row's tags are asked. As it always was.
    #   "subject"  a row's tags are asked only when the row is on the
    #              subject, the same two ways a fact has to be before it may
    #              ask by its name: by AGREEMENT (its tags name one of the
    #              other stores' first rows) or by STRENGTH (it sits at least
    #              as near the question as its store's usual best answer).
    #              A store with no habit yet cannot be judged by strength,
    #              and its rows radiate as before; so does a satellite whose
    #              core does. Rows that radiate are marked `radiates`.
    # "all" by default: seen on one real memory, not measured on a benchmark,
    # and in an install with one store there is nobody to agree with, so only
    # the nearer half of its answers would radiate.
    edge_rows: str = _DEFAULT_EDGE_ROWS
    # WHEN A NAME IS "ON EVERYTHING" (27 Nov 2026). The Callosum counts the names
    # on the rows it hands out (names.py) and stops asking the stores by a name
    # that is on more than this share of them: in an install, its own name and
    # its person's tag nearly everything and find everything. 0.15 was set on
    # one such install. Measured through Probe the same week, on corpora that
    # are ABOUT one thing it is far too low: a helix corpus learned helix,
    # auth, gateway, port and billing as names on everything, which are the
    # very things its questions ask about, and once warm its topic edges added
    # nothing (briefing coverage 0.681 cold with edges, 0.670 warm, the same
    # as no edges at all, over 59 briefings). With the tally off the same
    # edges rescued 4 answers of 57 where they had rescued 3. In the install the
    # line was drawn for, turning it off changed no answer and cost tokens.
    # So it is a knob: 0.15 as shipped, higher for a store about one subject,
    # 1.0 for never.
    name_share: float = _DEFAULT_NAME_SHARE
    # THE EDGE TWEAKS OF 26 NOV 2026, EACH A KNOB, EACH OFF AS SHIPPED (29 Nov).
    # They were built always-on in one afternoon and then measured through
    # Probe: level with 5.8.0 on 59 briefings, one answer gained on one set
    # and two lost on another. Not good enough to impose; worth being able to
    # measure one at a time, which is what a knob is for: every tweak gets a
    # knob or a setting, so Probe can test each one.
    #   edge_order     how the stores are asked to rank what a tag (or name)
    #                  lookup finds. "count": most shared tags, then nearest
    #                  (shipped). "rarity": the tags weighed by how rare each
    #                  is in that store, times nearness to the question.
    #   edge_witness   false: every fact a tag lookup finds may ride, and a
    #                  fact agrees with the lead memories on any shared name
    #                  (shipped). true: a fact found on ONE word out of its
    #                  key needs a second witness, in both directions (the
    #                  topics travel as one set per memory, and a lone word
    #                  rides only if it is near the question).
    #   witness_share  how much of a chamber's or a key's OWN words it takes
    #                  to name it. 0.5 is where it was drawn; it turned away
    #                  auth_jwt_leeway for answering to one word of three.
    #   name_near      spreads inside a store's usual best at which nearness
    #                  vouches for a lone word, and at which a row radiates
    #                  under edge_rows "subject". 0 is "as near as usual".
    #   name_strong    spreads inside its store's usual at which a fact may
    #                  ask by its name with nothing shared.
    edge_order: str = _DEFAULT_EDGE_ORDER
    edge_witness: bool = _DEFAULT_EDGE_WITNESS
    witness_share: float = _DEFAULT_WITNESS_SHARE
    name_near: float = _DEFAULT_NAME_NEAR
    name_strong: float = _DEFAULT_NAME_STRONG
    # THE QUESTION'S NAMES (6 Dec 2026; federation._append_name_edges has the
    # measurement). A topic edge follows tags borrowed from the rows the search
    # returned, a name edge follows the words of a fact's key: two hops from
    # the question, and on a real memory nine in ten of those edges were
    # strangers. Both knobs hold an edge to the question itself, in names, so
    # they mean the same whatever embedder a store runs.
    #   edge_said    true: only a tag or a name the question says is followed
    #                (its words or a plural, never a spelling slip). A question
    #                that says none of them gets no such edges.
    #   edge_words   the share of the question's words (0..1) a row must hold
    #                to ride as a topic or name edge. 0: any row rides.
    #   edge_words_other  true: the share is counted over the question's OTHER
    #                words, leaving out the tag or name the row was found by, so
    #                a project's name said in a short question is not the whole
    #                share by itself. A question that says only the name still
    #                gets its rows.
    edge_said: bool = _DEFAULT_EDGE_SAID
    edge_words: float = _DEFAULT_EDGE_WORDS
    edge_words_other: bool = _DEFAULT_EDGE_WORDS_OTHER
    # LEARNS (8 Dec 2026). Each store's habit and the names tally are learned from
    # every question asked (fit.py, names.py), which is right for a house and wrong
    # for a measurement: a run of two hundred questions nearly refills the habit's
    # window, so the last question of a run is judged by a different habit than the
    # first, and the second setting in a sweep by a habit the first one shaped.
    # false freezes both where they stand: nothing is learned and nothing forgotten.
    # With a habit handed over from the house under test (POST /learned) that is a
    # bake: learned once, where the real questions are asked, and the same for
    # every question of every run.
    learns: bool = _DEFAULT_LEARNS
    # FACT -> FACT edges (24 Nov 2026), the satellites' twin on the rigid side.
    # A Loci fact can rest on others (a citation: "this holds because that
    # does"). With this on, the fan asks Loci for each hit's citations inline
    # and appends the cited facts, as they read now, as MARKED edges
    # (source='citation-edge', edge_of naming the fact that cites them) after
    # the satellites and before the topic edges; the budget is shared
    # round-robin across the packet's facts. ON by default since 24 Nov 2026,
    # as the satellites are (follow suit with the satellites, for a good base
    # to build on): scored on Vellmarch's 44 skyway
    # questions it took a 1,000-token page from 0.43 to 1.00 with the top five
    # facts' reasons and moved no ordinary set. A store with no citations, or a
    # Loci from before them, sends none and the packet is what it was.
    citation_edges_enabled: bool = _DEFAULT_CITATION_EDGES
    citation_budget: int = _DEFAULT_CITATION_BUDGET
    # Design note, 24 Nov 2026: only the top X Loci facts get their reasons, and
    # the weaker ones don't. A relevance gate, not only a cap: a fact far down the
    # packet is less likely to be what was asked about, and on a page its reasons
    # cost room the ranked rows could have had. 0 = no gate.
    citation_top: int = _DEFAULT_CITATION_TOP
    # MULTI-HOP retrieval. Fusion reorders a packet; it CANNOT add a document
    # retrieval never returned - so a question whose answer shares no term with
    # the query ('supply chain for asper-k1' -> Sigma-Aldrich, which lives on
    # mat_cellulose_feed_supplier) is unreachable in one pass at ANY fusion
    # setting. A hop fixes that: round 1 fans the query, we lift BRIDGE TERMS
    # from what came back (tokens the packet has that the query didn't), and
    # round 2 fans those. See docs/SCC-MULTIHOP.md in SerenProbe.
    #
    # hops=1 is the Nano floor and the default: ZERO extra cost, byte-identical
    # to today's behavior. Opt in per deployment or per corpus; never a silent 2x.
    hops: int = _DEFAULT_HOPS
    hop_terms: int = _DEFAULT_HOP_TERMS
    hop_budget: int = _DEFAULT_HOP_BUDGET
    # A PAGE by default: when set, every search that brings no budget_tokens of
    # its own is packed to this many estimated tokens instead of trimmed to
    # n_results (see fusion.pack_to_budget). None keeps the row-count packet.
    budget_tokens: Optional[int] = _DEFAULT_BUDGET_TOKENS

    @property
    def enabled_stores(self) -> list[StoreConfig]:
        return [s for s in self.stores if s.enabled]

    @classmethod
    def from_dict(cls, d: Optional[dict[str, Any]]) -> "FederationConfig":
        """Build from a parsed dict. Tolerates None and missing keys - a
        config with no stores yields an empty (but valid) federation that
        simply returns no hits, rather than exploding at startup."""
        d = d or {}
        raw_stores = d.get("stores") or []
        stores: list[StoreConfig] = []
        seen: set[str] = set()
        for entry in raw_stores:
            try:
                sc = StoreConfig.from_dict(entry)
            except (KeyError, TypeError, ValueError):
                # A single malformed store entry is skipped, not fatal. The
                # rest of the fan still works - graceful degradation starts
                # at config-parse time, not just at call time.
                continue
            if sc.name in seen:
                # Duplicate name would scramble provenance + tie-break order.
                # Last-wins is silent and dangerous (the SerenMemory dup-block
                # bug); here we keep the first and drop the rest, deterministically.
                continue
            seen.add(sc.name)
            stores.append(sc)
        # Validate the merge mode where a human typo actually happens. Silent
        # config bugs are the expensive kind (cf. the SerenMemory duplicate-
        # `storage` block): an unknown mode would otherwise degrade to plain rrf
        # with zero signal. Warn loudly, fall back explicitly. (The engine also
        # normalizes defensively, so behavior is defined either way.)
        mode = str(d.get("fusion_mode", _DEFAULT_FUSION_MODE))
        if mode not in _VALID_FUSION_MODES:
            log.warning(
                "unknown fusion_mode %r in federation config (known: %s); "
                "falling back to %r",
                mode, sorted(_VALID_FUSION_MODES), _DEFAULT_FUSION_MODE)
            mode = _DEFAULT_FUSION_MODE
        if "authority_margin" in d:
            log.warning("federation.authority_margin was removed on 7 Nov 2026 (measured: it never "
                        "changed a packet); the key is ignored")
        order = str(d.get("satellite_order", _DEFAULT_SATELLITE_ORDER))
        if order not in _VALID_SATELLITE_ORDERS:
            log.warning("unknown satellite_order %r in federation config (known: %s); falling back to %r",
                        order, list(_VALID_SATELLITE_ORDERS), _DEFAULT_SATELLITE_ORDER)
            order = _DEFAULT_SATELLITE_ORDER
        edge_order = str(d.get("edge_order", _DEFAULT_EDGE_ORDER))
        if edge_order not in _VALID_EDGE_ORDERS:
            log.warning("unknown edge_order %r; valid: %s. Using %r.", edge_order, list(_VALID_EDGE_ORDERS), _DEFAULT_EDGE_ORDER)
            edge_order = _DEFAULT_EDGE_ORDER
        edge_rows = str(d.get("edge_rows", _DEFAULT_EDGE_ROWS))
        if edge_rows not in _VALID_EDGE_ROWS:
            log.warning("unknown edge_rows %r; valid: %s. Using %r.", edge_rows, list(_VALID_EDGE_ROWS), _DEFAULT_EDGE_ROWS)
            edge_rows = _DEFAULT_EDGE_ROWS
        return cls(
            stores=stores,
            k=int(d.get("k", _DEFAULT_K)),
            n_results=int(d.get("n_results", _DEFAULT_N_RESULTS)),
            fetch_multiplier=int(d.get("fetch_multiplier", _DEFAULT_FETCH_MULTIPLIER)),
            per_store_timeout_s=float(d.get("per_store_timeout_s", _DEFAULT_TIMEOUT_S)),
            fusion_mode=mode,
            min_per_store=int(d.get("min_per_store", _DEFAULT_MIN_PER_STORE)),
            edges_enabled=bool(d.get("edges_enabled", _DEFAULT_EDGES_ENABLED)),
            edge_budget=int(d.get("edge_budget", _DEFAULT_EDGE_BUDGET)),
            satellite_edges_enabled=bool(d.get("satellite_edges_enabled", _DEFAULT_SATELLITE_EDGES)),
            satellite_budget=int(d.get("satellite_budget", _DEFAULT_SATELLITE_BUDGET)),
            satellite_share=clamp_satellite_share(d.get("satellite_share", _DEFAULT_SATELLITE_SHARE)),
            satellite_share_from=max(0, int(d.get("satellite_share_from", _DEFAULT_SATELLITE_SHARE_FROM) or 0)),
            satellite_share_full=max(0, int(d.get("satellite_share_full", _DEFAULT_SATELLITE_SHARE_FULL) or 0)),
            satellite_top=max(0, int(d.get("satellite_top", _DEFAULT_SATELLITE_TOP))),
            satellites_per_core=max(0, int(d.get("satellites_per_core", _DEFAULT_SATELLITES_PER_CORE))),
            satellite_order=order,
            name_budget=max(0, int(d.get("name_budget", _DEFAULT_NAME_BUDGET) or 0)),
            edge_rows=edge_rows,
            name_share=clamp_share(d.get("name_share", _DEFAULT_NAME_SHARE)),
            edge_order=edge_order,
            edge_witness=bool(d.get("edge_witness", _DEFAULT_EDGE_WITNESS)),
            witness_share=_as_float(d.get("witness_share"), _DEFAULT_WITNESS_SHARE, 0.0, 1.0),
            name_near=_as_float(d.get("name_near"), _DEFAULT_NAME_NEAR),
            name_strong=_as_float(d.get("name_strong"), _DEFAULT_NAME_STRONG),
            edge_said=bool(d.get("edge_said", _DEFAULT_EDGE_SAID)),
            edge_words=_as_float(d.get("edge_words"), _DEFAULT_EDGE_WORDS, 0.0, 1.0),
            edge_words_other=bool(d.get("edge_words_other", _DEFAULT_EDGE_WORDS_OTHER)),
            learns=bool(d.get("learns", _DEFAULT_LEARNS)),
            citation_edges_enabled=bool(d.get("citation_edges_enabled", _DEFAULT_CITATION_EDGES)),
            citation_budget=max(0, int(d.get("citation_budget", _DEFAULT_CITATION_BUDGET))),
            citation_top=max(0, int(d.get("citation_top", _DEFAULT_CITATION_TOP))),
            hops=max(1, int(d.get("hops", _DEFAULT_HOPS))),          # < 1 is meaningless; clamp, never crash
            hop_terms=int(d.get("hop_terms", _DEFAULT_HOP_TERMS)),
            hop_budget=int(d.get("hop_budget", _DEFAULT_HOP_BUDGET)),
            budget_tokens=int(d["budget_tokens"]) if d.get("budget_tokens") else _DEFAULT_BUDGET_TOKENS,
        )

    @classmethod
    def from_yaml(cls, path: str) -> "FederationConfig":
        """Load from a YAML file. Missing file or unparseable YAML -> empty
        federation (lenient, like McpConfig). Import yaml lazily so the core
        package doesn't hard-depend on PyYAML for the in-memory path."""
        try:
            import yaml  # type: ignore
            with open(path, "r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
            return cls.from_dict(data if isinstance(data, dict) else {})
        except FileNotFoundError:
            return cls.from_dict({})
        except Exception:  # noqa: BLE001 - malformed yaml degrades to empty, never crashes the fan
            return cls.from_dict({})


# ════════════════════════════════════════════════════════════════════════
# Service-layer config - the deployment shell around the pure fusion engine.
# Kept as dataclasses too, so importing the engine (fusion/adapters/federation)
# never drags in pydantic. The yaml SHAPE matches the family - server / <data>
# / tls sections, where SCC's <data> section is `federation:` (its stores are
# its storage) - even though the impl is dataclass rather than pydantic. The
# operator-visible surface is identical; only an internal dependency differs.
# ════════════════════════════════════════════════════════════════════════


# ServerConfig and TlsConfig are imported from SerenMeninges (top of file).
# SCC's local copies were byte-identical dataclasses, so adopting the shared
# ones is a pure delete - SCC gains the bearer-token POINTERS (env/keyring) and
# resolve_bearer() for free, and a shared-shape fix lands here automatically.
# Port stays leaf-owned: load_config passes default_port=7423 to from_dict.


@dataclass
class UpdatesConfig:
    """\"Is there a newer seren-corpus-callosum\" checking. Cosmetic, opt-outable.

    Needs seren-meninges[updates]. Without it the check reports
    status="unavailable" rather than silently reading as "you're current" -
    see seren_meninges/updates.py for why that distinction is load-bearing.
    """
    enabled: bool = True
    check_interval_hours: float = 6.0
    index_url: str = "https://pypi.org/pypi/{distribution}/json"
    allow_prerelease: bool = False

    @classmethod
    def from_dict(cls, d: Optional[dict[str, Any]]) -> "UpdatesConfig":
        d = d or {}
        default = cls()
        raw = d.get("check_interval_hours")
        try:
            hours = float(raw) if raw is not None else default.check_interval_hours
        except (TypeError, ValueError):
            hours = default.check_interval_hours
        return cls(
            enabled=bool(d.get("enabled", True)),
            check_interval_hours=hours if hours > 0 else default.check_interval_hours,
            index_url=str(d.get("index_url", "") or default.index_url),
            allow_prerelease=bool(d.get("allow_prerelease", False)),
        )


@dataclass
class CorpusCallosumConfig:
    """The whole service: server + tls + the federation it fans across."""

    server: ServerConfig = field(default_factory=lambda: ServerConfig(port=7423))
    tls: TlsConfig = field(default_factory=TlsConfig)
    updates: UpdatesConfig = field(default_factory=UpdatesConfig)
    federation: FederationConfig = field(default_factory=FederationConfig)
    # Where UI-added stores persist (the runtime overlay). Set by load_config;
    # the POST/DELETE /stores handlers write here.
    runtime_stores_path: Optional[str] = None
    # The yaml load_config read (or would have read): GET /knobs reads it
    # again to show what comes back after a restart beside what runs now.
    config_path: Optional[str] = None
    # Where what the Callosum learns from its traffic (each store's habit, the
    # names tally) is kept across a restart, as one JSON file (learned.py).
    # load_config puts it beside the config file (learned-state.json) unless
    # the yaml says otherwise; "" or off keeps nothing. None (a config built in
    # code, or no config file): nothing is written, every start is cold.
    state_path: Optional[str] = None
    # The sky viewer's home project: the one project drawn in the warm hue and
    # stood next to the shared ones. Blank, the default: no project is set apart.
    home_project: Optional[str] = None


def _apply_env_overrides(cfg: "CorpusCallosumConfig") -> "CorpusCallosumConfig":
    """SEREN_SCC_* env wins last, same precedence shape as the family's
    SEREN_<X>_*. (SCC is the project's established short name for the callosum;
    swap the prefix here if you'd rather spell it out.)"""
    env = os.environ
    if v := env.get("SEREN_SCC_HOST"):
        cfg.server.host = v
    if v := env.get("SEREN_SCC_PORT"):
        cfg.server.port = int(v)
    if v := env.get("SEREN_SCC_BEARER_TOKEN"):
        cfg.server.bearer_token = v
    if v := env.get("SEREN_SCC_BEARER_TOKEN_ENV"):
        cfg.server.bearer_token_env = v
    if v := env.get("SEREN_SCC_BEARER_TOKEN_KEYRING"):
        cfg.server.bearer_token_keyring = v
    if v := env.get("SEREN_SCC_TRUST_SYSTEM_STORE"):
        cfg.tls.trust_system_store = v.lower() in ("1", "true", "yes", "on")
    # Update checking is cosmetic, so it gets a deploy-time off switch that
    # needs no config file - handy for a systemd unit or a locked-down box
    # that must not make outbound calls.
    if (v := os.getenv("SEREN_SCC_UPDATES_ENABLED")) is not None:
        cfg.updates.enabled = v.strip().lower() in ("1", "true", "yes", "on")
    if (v := os.getenv("SEREN_SCC_STATE_PATH")) is not None:
        cfg.state_path = None if _says_off(v) else v.strip()
    if (v := os.getenv("SEREN_SCC_HOME_PROJECT")) is not None:
        cfg.home_project = v.strip() or None
    return cfg


def _says_off(v: Any) -> bool:
    """A state_path that keeps nothing: blank, or off (yaml reads a bare `off`
    as false)."""
    return v is None or v is False or str(v).strip().lower() in ("", "off", "none", "false", "no")


def _state_path(data: dict, cfg_path: Path) -> Optional[str]:
    """state_path from the yaml: a path; "" or off for nothing; not said at all,
    beside the config file (as the runtime overlay is), when there is one."""
    if "state_path" not in data:
        return default_state_path(cfg_path)
    v = data.get("state_path")
    return None if _says_off(v) else str(v).strip()


def load_config(path: Optional[str] = None) -> "CorpusCallosumConfig":
    """Defaults -> yaml -> env (later wins), parallel to seren_loci.load_config.
    A missing file is fine: defaults + env is a valid zero-config run - it just
    fans across no stores until you add some. yaml is imported lazily so the
    engine import path stays light."""
    data: dict[str, Any] = {}
    candidate = path or os.environ.get("SEREN_SCC_CONFIG") or "seren-corpus-callosum.yaml"
    cfg_path = Path(os.path.expanduser(candidate))
    if cfg_path.is_file():
        try:
            import yaml  # type: ignore
            with open(cfg_path, "r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
        except Exception:  # noqa: BLE001 - unreadable config degrades to defaults, never crashes
            data = {}
    fed = FederationConfig.from_dict(data.get("federation"))

    # -- runtime overlay --
    # UI-added stores live in a separate machine-managed JSON file so the
    # hand-authored yaml stays pristine. Merge them on top of the base stores
    # here (base WINS on a name collision), flagged managed=True so the UI and
    # DELETE know they're the removable ones.
    overlay_file = overlay_path_for(candidate)
    seen = {s.name for s in fed.stores}
    for entry in load_overlay(overlay_file):
        try:
            sc = StoreConfig.from_dict({**entry, "managed": True})
        except (KeyError, TypeError, ValueError):
            continue  # a malformed overlay entry is skipped, never fatal
        if sc.name in seen:
            continue
        seen.add(sc.name)
        fed.stores.append(sc)

    cfg = CorpusCallosumConfig(
        server=ServerConfig.from_dict(data.get("server"), default_port=7423),
        tls=TlsConfig.from_dict(data.get("tls")),
        updates=UpdatesConfig.from_dict(data.get("updates")),
        federation=fed,
        runtime_stores_path=str(overlay_file),
        config_path=str(cfg_path),
        state_path=_state_path(data, cfg_path),
        home_project=(str(data.get("home_project")).strip() or None) if data.get("home_project") else None,
    )
    return _apply_env_overrides(cfg)
