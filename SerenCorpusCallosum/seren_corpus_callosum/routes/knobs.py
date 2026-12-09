"""
seren_corpus_callosum.routes.knobs
═══════════════════════════════════════════════════════════════════════

    GET /knobs - every setting the callosum runs with, read off in one place,
                 each with the plain words for what it does.

20 Oct 2026: "for the callosum, a way to view what the settings for
stores, the knobs that get twiddled, so it's easy for someone who isn't me to
be able to read off what they are without having to dig."

Three columns per knob, because three things can disagree: what the fan is
RUNNING with now (POST /configure changes it until the next restart), what the
yaml SAYS (what comes back after a restart), and the DEFAULT (what you get by
saying nothing). A row where live != yaml is a twiddle somebody made and did
not write down; a row where yaml != default is a choice somebody made on
purpose. Secrets never appear: a bearer is reported by WHERE it comes from
(inline / env / keyring / open), never by value.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request

from ..config import (
    _DEFAULT_BUDGET_TOKENS, _DEFAULT_CITATION_BUDGET, _DEFAULT_CITATION_EDGES, _DEFAULT_CITATION_TOP,
    _DEFAULT_EDGE_BUDGET, _DEFAULT_EDGES_ENABLED, _DEFAULT_FETCH_MULTIPLIER,
    _DEFAULT_FLOOR, _DEFAULT_FUSION_MODE, _DEFAULT_HOP_BUDGET, _DEFAULT_HOP_TERMS, _DEFAULT_HOPS, _DEFAULT_K,
    _DEFAULT_EDGE_ROWS, _DEFAULT_NAME_SHARE, _DEFAULT_EDGE_ORDER, _DEFAULT_EDGE_WITNESS, _DEFAULT_WITNESS_SHARE,
    _DEFAULT_NAME_NEAR, _DEFAULT_NAME_STRONG, _DEFAULT_EDGE_SAID, _DEFAULT_EDGE_WORDS, _DEFAULT_EDGE_WORDS_OTHER, _DEFAULT_LEARNS, _DEFAULT_MIN_PER_STORE, _DEFAULT_N_RESULTS, _DEFAULT_NAME_BUDGET, _DEFAULT_SATELLITE_BUDGET, _DEFAULT_SATELLITE_EDGES,
    _DEFAULT_SATELLITE_ORDER, _DEFAULT_SATELLITE_SHARE, _DEFAULT_SATELLITE_SHARE_FROM, _DEFAULT_SATELLITE_SHARE_FULL,
    _DEFAULT_SATELLITE_TOP, _DEFAULT_SATELLITES_PER_CORE,
    _DEFAULT_TIMEOUT_S, _DEFAULT_WEIGHT, FederationConfig, StoreConfig,
)
from .stores import SUPPORTED_KNOBS

router = APIRouter(tags=["knobs"])

# The federation knobs, in the order someone tuning the fan meets them: what
# comes back, how it is merged, what is added after the merge, the second
# round. `what` is the sentence for someone who is not the author.
FEDERATION_KNOBS: list[tuple[str, Any, str]] = [
    ("n_results", _DEFAULT_N_RESULTS,
     "How many merged hits a search returns when the caller does not say."),
    ("budget_tokens", _DEFAULT_BUDGET_TOKENS,
     "The token knob. Set, every search that brings no budget of its own is packed to about this many tokens "
     "(the ranked hits and their addenda, filled until the page is full) instead of cut at n_results rows. "
     "Empty keeps the row count. A caller's own budget_tokens always wins."),
    ("fetch_multiplier", _DEFAULT_FETCH_MULTIPLIER,
     "Each store is asked for n_results times this, so the merge has candidates to choose from."),
    ("per_store_timeout_s", _DEFAULT_TIMEOUT_S,
     "A store slower than this many seconds is skipped for that one call; the others still answer."),
    ("fusion_mode", _DEFAULT_FUSION_MODE,
     "How stores are merged. rrf reads only each store's rank order, so it is right even when the stores use "
     "different embedders; rrf_pct and percentile also read the scores, as a common currency across N stores."),
    ("k", _DEFAULT_K,
     "The RRF damping constant: a hit is worth weight / (k + rank). Lower lets rank 1 dominate, higher "
     "flattens the ranks so rank 1 and rank 5 count nearly the same. 60 is the textbook value."),
    ("min_per_store", _DEFAULT_MIN_PER_STORE,
     "Every store that answered keeps at least this many of its top hits through the final trim, so the packet "
     "stays a briefing (a fact and a scar) instead of all one kind. 0 is pure top-n."),
    ("edges_enabled", _DEFAULT_EDGES_ENABLED,
     "After the merge, a few entries that share a topic TAG with the packet are appended, marked topic-edge: "
     "the scar the wording buried. Off means a pure vector fan."),
    ("edge_budget", _DEFAULT_EDGE_BUDGET,
     "How many topic edges may be appended. They ride after the n_results packet, never in its slots."),
    ("satellite_edges_enabled", _DEFAULT_SATELLITE_EDGES,
     "A long-term core in the packet brings its newest satellites (the dated episodes behind it) and the core it "
     "superseded, marked satellite-edge / supersedes-edge, after the ranked hits."),
    ("satellite_budget", _DEFAULT_SATELLITE_BUDGET,
     "How many satellite entries may be appended in all, shared round-robin across the packet's cores so one busy "
     "core cannot take them all. A count: it is the cap on a row-count packet, and on a page whose "
     "satellite_share is 0."),
    ("satellite_share", _DEFAULT_SATELLITE_SHARE,
     "On a page, the fraction of it a core's episodes may take. They are given room: the lowest-ranked rows give "
     "up exactly what the episodes cost, so a bigger page brings more of them, and an episode already shown on "
     "its core's row is not repeated. 0 keeps them to whatever the page has left, up to satellite_budget. "
     "Never more than half a page, reasons included."),
    ("satellite_share_from", _DEFAULT_SATELLITE_SHARE_FROM,
     "The share grows with the page. A page of this many tokens or fewer gets none of it and is packed as at "
     "satellite_share 0: on a small page, room for episodes is room taken from rows it cannot spare. 0 draws no "
     "such line."),
    ("satellite_share_full", _DEFAULT_SATELLITE_SHARE_FULL,
     "A page of this many tokens or more gets the whole satellite_share; between satellite_share_from and this, "
     "the share grows in a straight line. 0 gives the whole share at every size."),
    ("satellite_top", _DEFAULT_SATELLITE_TOP,
     "Only the top this-many cores of the packet bring their episodes; a core further down is less likely to be "
     "what was asked about. 0 lets every core in the packet bring them."),
    ("satellites_per_core", _DEFAULT_SATELLITES_PER_CORE,
     "How many episodes Memory is asked to hand over for each core. A Memory from before 24 Nov 2026 sends "
     "three whatever is asked."),
    ("satellite_order", _DEFAULT_SATELLITE_ORDER,
     "Which of a core's episodes come first. recent: the newest. match: the ones that matched the question, "
     "nearest first, then the newest. A Memory from before 24 Nov 2026 sends the newest whatever is asked."),
    ("name_budget", _DEFAULT_NAME_BUDGET,
     "How many episodes a fact may bring by its NAME: its project and key are asked of the stores that keep topics, "
     "the way a memory's tags already are, and what is tagged with them is appended, marked name-edge and saying "
     "which fact brought it. 0 brings none. Exact tags only, so it finds something only where topics name things."),
    ("edge_rows", _DEFAULT_EDGE_ROWS,
     "Which rows the topic edges radiate from. all: every row's tags are asked of the stores, as ever. subject: only "
     "the rows that are on the subject, by agreement (its tags name one of the other store's first rows) or by "
     "strength (it sits as near the question as its store's usual best). A store with no habit yet radiates as before."),
    ("name_share", _DEFAULT_NAME_SHARE,
     "A name on more than this share of the rows the Callosum has lately handed out is taken to be on everything "
     "here (an install's own name, its person's) and the stores are not asked by it. 0.15 suits an install about many "
     "things. A store about ONE thing wants it higher, or its own subject is silenced once it warms up. 1.0 is never."),
    ("edge_order", _DEFAULT_EDGE_ORDER,
     "How the stores are asked to rank what a tag (or name) lookup finds. count: most shared tags, then the nearest "
     "to the question (shipped). rarity: the shared tags weighed by how rare each is in that store, times nearness. "
     "A store from before the field sends its own order."),
    ("edge_witness", _DEFAULT_EDGE_WITNESS,
     "Hold a fact found on ONE word out of its key to a second witness, both ways round: the packet's tags go to the "
     "fact store one set per memory, a lone word rides only if the fact is near the question, and a fact agrees with "
     "the lead memories only on a name that names it. Off: every fact a lookup finds may ride, as shipped."),
    ("witness_share", _DEFAULT_WITNESS_SHARE,
     "With edge_witness (and edge_rows subject): how much of a chamber's or a key's own words it takes to name it. "
     "0.5 is half. Lower lets one word of a three-word key stand; 1.0 wants them all."),
    ("name_near", _DEFAULT_NAME_NEAR,
     "How near the question a thing must sit, in spreads inside its store's usual best answer, for nearness to vouch "
     "for it (a lone word under edge_witness, a row under edge_rows subject). 0 is as near as usual; negative is looser."),
    ("name_strong", _DEFAULT_NAME_STRONG,
     "How far inside its store's usual best answer a fact must sit, in spreads, to ask by its name with nothing "
     "shared (name_budget). Lower lets more facts ask."),
    ("edge_said", _DEFAULT_EDGE_SAID,
     "Topic and name edges follow only a tag or a name the question itself says (its words or a plural, never a "
     "spelling slip). A tag borrowed from a returned row, or a word out of a fact's key, that the question never said "
     "is not asked. Off: every tag on the packet's rows is asked, as shipped."),
    ("edge_words", _DEFAULT_EDGE_WORDS,
     "The share of the question's words (0 to 1) a row must hold to ride as a topic or name edge. 0.25 is a quarter. "
     "0: any tagged row rides, as shipped."),
    ("edge_words_other", _DEFAULT_EDGE_WORDS_OTHER,
     "Count edge_words over the question's OTHER words: the tag or name a row was found by is left out, so a project's "
     "name said in a short question is not the whole share by itself. Off: every word of the question counts."),
    ("learns", _DEFAULT_LEARNS,
     "Whether each store's habit and the names tally learn from the questions asked. On for a house. Off freezes both "
     "where they stand, so every question of a run, and every setting of a sweep, is judged by the same habit: the one "
     "handed over with POST /learned, when the Callosum under test is a copy."),
    ("citation_edges_enabled", _DEFAULT_CITATION_EDGES,
     "A fact in the packet brings the facts it rests on (its Loci citations, the skyways), as they read now, "
     "marked citation-edge, after the satellites: the reason a fact holds, handed over with it."),
    ("citation_budget", _DEFAULT_CITATION_BUDGET,
     "How many cited facts may be appended in all, shared round-robin across the packet's facts so one fact "
     "resting on many cannot take them all."),
    ("citation_top", _DEFAULT_CITATION_TOP,
     "Only the top this-many facts of the packet bring their reasons; a fact further down is less likely to be "
     "what was asked about. 0 lets every fact in the packet bring them. On a page the reasons are given room: "
     "the lowest-ranked rows give up exactly what the reasons cost."),
    ("hops", _DEFAULT_HOPS,
     "Retrieval rounds. 1 is one pass. 2 lifts bridge terms from what round one found and fans them again, which "
     "reaches an answer that shares no word with the question. Costs a second fan; never on by accident."),
    ("hop_terms", _DEFAULT_HOP_TERMS,
     "How many bridge terms are lifted from round one to query round two (no model in the loop, just tokens)."),
    ("hop_budget", _DEFAULT_HOP_BUDGET,
     "How many hop hits may be appended, after the packet and the edges."),
]

STORE_KNOBS: list[tuple[str, Any, str]] = [
    ("weight", _DEFAULT_WEIGHT,
     "Cross-store trust: this store's ranks are multiplied by it in the merge. The one lever that says one "
     "store's opinion counts for more than another's."),
    ("floor", _DEFAULT_FLOOR,
     "Hits under this base relevance are dropped before the merge, so a store cannot win rank 1 with garbage. "
     "0 trusts the store's own ordering; ~0.3 for a noisy one."),
    ("enabled", True,
     "Off keeps the entry but takes the store out of the fan."),
]


def _auth_source(s: StoreConfig) -> str:
    if s.token_keyring:
        return "keyring"
    if s.token_env:
        return f"env ${s.token_env}"
    if s.token:
        return "inline"
    return "open"


def _server_auth(server: Any) -> str:
    if getattr(server, "bearer_token_keyring", ""):
        return "keyring"
    if getattr(server, "bearer_token_env", ""):
        return f"env ${server.bearer_token_env}"
    if getattr(server, "bearer_token", ""):
        return "inline"
    return "open"


def _read_yaml(path: str | None) -> dict[str, Any] | None:
    """The yaml as it reads NOW, or None when there is none to read. What
    comes back after a restart, beside what runs now."""
    if not path:
        return None
    p = Path(os.path.expanduser(path))
    if not p.is_file():
        return None
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - an unreadable yaml is reported as such, never a 500
        return None


def _row(key: str, live: Any, yaml_val: Any, default: Any, what: str, yaml_known: bool,
         runtime_settable: bool | None = None) -> dict[str, Any]:
    row = {"key": key, "live": live, "yaml": yaml_val if yaml_known else None, "default": default, "what": what,
           "is_default": live == default,
           "twiddled": (yaml_known and yaml_val != live)}
    if runtime_settable is not None:
        row["runtime_settable"] = runtime_settable
    return row


@router.get("/knobs")
async def knobs(request: Request) -> dict:
    cfg = request.app.state.config
    fed: FederationConfig = cfg.federation
    config_path = getattr(cfg, "config_path", None)
    data = _read_yaml(config_path)
    yaml_known = data is not None
    yaml_fed = (data or {}).get("federation") or {}
    yaml_fed = yaml_fed if isinstance(yaml_fed, dict) else {}
    yaml_stores = {str(s.get("name")): s for s in (yaml_fed.get("stores") or []) if isinstance(s, dict)}

    federation = [
        _row(key, getattr(fed, key), yaml_fed.get(key, default), default, what, yaml_known,
             runtime_settable=(key in SUPPORTED_KNOBS))
        for key, default, what in FEDERATION_KNOBS
    ]

    stores = []
    for s in fed.stores:
        ys = yaml_stores.get(s.name)
        stores.append({
            "name": s.name, "type": s.type, "url": s.url, "managed": s.managed,
            "where": "overlay (added from the UI)" if s.managed else ("yaml" if ys is not None or not yaml_known else "not in the yaml"),
            "auth": _auth_source(s),
            "options": dict(s.options or {}),
            "knobs": [
                _row(key, getattr(s, key), (ys or {}).get(key, default) if ys is not None else default, default, what,
                     yaml_known and ys is not None, runtime_settable=(key in ("weight", "floor")))
                for key, default, what in STORE_KNOBS
            ],
        })

    env_overrides = sorted(k for k in os.environ if k.startswith("SEREN_SCC_"))
    overlay = getattr(cfg, "runtime_stores_path", None)
    return {
        "ok": True,
        "where": {
            "config_path": config_path,
            "config_exists": yaml_known,
            "overlay_path": overlay,
            "overlay_exists": bool(overlay) and Path(os.path.expanduser(str(overlay))).is_file(),
            "env_overrides": env_overrides,       # names only: a value here may be a token
        },
        "server": {
            "host": cfg.server.host, "port": cfg.server.port, "auth": _server_auth(cfg.server),
            "tls": {k: v for k, v in vars(cfg.tls).items() if not isinstance(v, str) or "key" not in k.lower()},
        },
        "updates": {"enabled": cfg.updates.enabled, "check_interval_hours": cfg.updates.check_interval_hours,
                    "allow_prerelease": cfg.updates.allow_prerelease},
        "federation": federation,
        "stores": stores,
        "runtime_settable": SUPPORTED_KNOBS,
        "note": "live is what the fan runs with now; yaml is what comes back after a restart; default is what "
                "you get by saying nothing. POST /configure changes live only.",
    }
