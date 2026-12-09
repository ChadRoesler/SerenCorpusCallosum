"""
seren_corpus_callosum.routes.configure
═══════════════════════════════════════════════════════════════════════

Dynamic runtime configuration for the SCC federation.

    POST /configure  - update k, fusion_mode, authority_margin,
                       min_per_store, edges_enabled, edge_budget,
                       and per-store weight/floor overrides

All parameters are optional; only supplied fields are changed. The live
Federation is rebuilt so the next /search picks up the new values without
a restart.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Body, HTTPException, Request

from ..config import FederationConfig
from ..federation import Federation
from ..models.schemas import ConfigureRequest

router = APIRouter(tags=["configure"])
log = logging.getLogger("seren_corpus_callosum.configure")


def _rebuild_federation(state, cfg: FederationConfig) -> Federation:
    """Build a fresh Federation from the updated config, reusing the transport
    AND the health tracker - a rebuild used to hand the fan a fresh tracker,
    so every /configure reset /health/stores to nothing."""
    return Federation(cfg, state.transport, health_tracker=getattr(state, "health", None),
                      fit=getattr(getattr(state, "federation", None), "fit", None),
                      names=getattr(getattr(state, "federation", None), "names", None))


@router.post("/configure")
async def configure(request: Request, params: ConfigureRequest = Body(...)) -> dict:
    """Update runtime federation parameters.

    Only supplied fields are changed; omitted fields keep their current values.
    Per-store overrides in ``stores`` mutate weight/floor on matching stores.
    """
    cfg: FederationConfig = request.app.state.config.federation

    # -- Federation-level params --
    if params.k is not None:
        cfg.k = params.k
    if params.fusion_mode is not None:
        from ..fusion import _VALID_FUSION_MODES
        mode = params.fusion_mode
        if mode not in _VALID_FUSION_MODES:
            raise HTTPException(
                422, f"unknown fusion_mode {mode!r}; valid: {sorted(_VALID_FUSION_MODES)}"
            )
        cfg.fusion_mode = mode
    if params.min_per_store is not None:
        cfg.min_per_store = params.min_per_store
    if params.edges_enabled is not None:
        cfg.edges_enabled = params.edges_enabled
    if params.edge_budget is not None:
        cfg.edge_budget = params.edge_budget
    if params.satellite_edges_enabled is not None:
        cfg.satellite_edges_enabled = params.satellite_edges_enabled
    if params.satellite_budget is not None:
        cfg.satellite_budget = max(0, params.satellite_budget)
    if params.satellite_share is not None:
        from ..config import clamp_satellite_share
        cfg.satellite_share = clamp_satellite_share(params.satellite_share)
    if params.satellite_share_from is not None:
        cfg.satellite_share_from = max(0, params.satellite_share_from)
    if params.satellite_share_full is not None:
        cfg.satellite_share_full = max(0, params.satellite_share_full)
    if params.satellite_top is not None:
        cfg.satellite_top = max(0, params.satellite_top)
    if params.satellites_per_core is not None:
        cfg.satellites_per_core = max(0, params.satellites_per_core)
    if params.satellite_order is not None:
        from ..config import _VALID_SATELLITE_ORDERS
        if params.satellite_order not in _VALID_SATELLITE_ORDERS:
            raise HTTPException(
                422, f"unknown satellite_order {params.satellite_order!r}; valid: {list(_VALID_SATELLITE_ORDERS)}")
        cfg.satellite_order = params.satellite_order
    if params.name_budget is not None:
        cfg.name_budget = max(0, params.name_budget)
    if params.name_share is not None:
        from ..names import clamp_share
        cfg.name_share = clamp_share(params.name_share)
    if params.edge_order is not None:
        from ..config import _VALID_EDGE_ORDERS
        if params.edge_order not in _VALID_EDGE_ORDERS:
            raise HTTPException(422, f"unknown edge_order {params.edge_order!r}; valid: {list(_VALID_EDGE_ORDERS)}")
        cfg.edge_order = params.edge_order
    if params.edge_witness is not None:
        cfg.edge_witness = bool(params.edge_witness)
    if params.witness_share is not None:
        cfg.witness_share = max(0.0, min(1.0, float(params.witness_share)))
    if params.name_near is not None:
        cfg.name_near = float(params.name_near)
    if params.name_strong is not None:
        cfg.name_strong = float(params.name_strong)
    if params.edge_said is not None:
        cfg.edge_said = bool(params.edge_said)
    if params.edge_words is not None:
        cfg.edge_words = max(0.0, min(1.0, float(params.edge_words)))
    if params.edge_words_other is not None:
        cfg.edge_words_other = bool(params.edge_words_other)
    if params.learns is not None:
        cfg.learns = bool(params.learns)
    if params.edge_rows is not None:
        from ..config import _VALID_EDGE_ROWS
        if params.edge_rows not in _VALID_EDGE_ROWS:
            raise HTTPException(422, f"unknown edge_rows {params.edge_rows!r}; valid: {list(_VALID_EDGE_ROWS)}")
        cfg.edge_rows = params.edge_rows
    if params.citation_edges_enabled is not None:
        cfg.citation_edges_enabled = params.citation_edges_enabled
    if params.citation_budget is not None:
        cfg.citation_budget = max(0, params.citation_budget)
    if params.citation_top is not None:
        cfg.citation_top = max(0, params.citation_top)
    if params.n_results is not None:
        cfg.n_results = params.n_results
    if params.fetch_multiplier is not None:
        cfg.fetch_multiplier = params.fetch_multiplier
    if params.budget_tokens is not None or "budget_tokens" in params.model_fields_set:
        # 0 clears the default page; searches go back to the n_results packet. So
        # does a null that was SENT (8 Dec 2026): GET /stores reports no page as
        # null, a caller putting things back sends that back, and it used to read
        # as "not sent" and leave the page on.
        cfg.budget_tokens = params.budget_tokens if (params.budget_tokens or 0) > 0 else None
    if params.per_store_timeout_s is not None:
        cfg.per_store_timeout_s = params.per_store_timeout_s
        # The fan's wait_for reads the config live; the httpx client does not.
        tx = getattr(request.app.state, "transport", None)
        if hasattr(tx, "set_timeout"):
            tx.set_timeout(cfg.per_store_timeout_s)
    if params.hops is not None:
        # < 1 is meaningless (zero retrieval rounds retrieves nothing). Clamp.
        cfg.hops = max(1, params.hops)
    if params.hop_terms is not None:
        cfg.hop_terms = params.hop_terms
    if params.hop_budget is not None:
        cfg.hop_budget = params.hop_budget

    # -- Per-store overrides --
    if params.stores:
        for override in params.stores:
            name = override.get("name", "")
            if not name:
                continue
            match = next((s for s in cfg.stores if s.name == name), None)
            if match is None:
                raise HTTPException(404, f"no store named {name!r}")
            w = override.get("weight")
            f = override.get("floor")
            if w is not None:
                match.weight = float(w)
            if f is not None:
                match.floor = float(f)
            if override.get("habit_floor") is not None:
                # an adapter option, not a field: 0 turns it off again
                match.options = {**(match.options or {}), "habit_floor": max(0.0, float(override["habit_floor"]))}

    # Rebuild the live federation so the new values take effect immediately.
    request.app.state.federation = _rebuild_federation(request.app.state, cfg)
    if params.name_share is not None:
        # the rebuild keeps the install's tally and what it has counted; only its line moves
        request.app.state.federation.names.set_share(cfg.name_share)

    # Build a summary of what changed
    changed = {}
    ignored = {}
    if params.authority_margin is not None:
        ignored["authority_margin"] = ("removed 7 Nov 2026: the confident-store promotion never changed a "
                                       "packet in 1,152 measured combinations; nothing was set")
    if params.k is not None:
        changed["k"] = cfg.k
    if params.fusion_mode is not None:
        changed["fusion_mode"] = cfg.fusion_mode
    if params.min_per_store is not None:
        changed["min_per_store"] = cfg.min_per_store
    if params.edges_enabled is not None:
        changed["edges_enabled"] = cfg.edges_enabled
    if params.edge_budget is not None:
        changed["edge_budget"] = cfg.edge_budget
    if params.satellite_edges_enabled is not None:
        changed["satellite_edges_enabled"] = cfg.satellite_edges_enabled
    if params.satellite_budget is not None:
        changed["satellite_budget"] = cfg.satellite_budget
    for knob in ("satellite_share", "satellite_share_from", "satellite_share_full", "satellite_top", "satellites_per_core", "satellite_order", "name_budget", "edge_rows", "name_share",
                 "edge_order", "edge_witness", "witness_share", "name_near", "name_strong", "edge_said", "edge_words", "edge_words_other", "learns"):
        if getattr(params, knob) is not None:
            changed[knob] = getattr(cfg, knob)
    if params.citation_edges_enabled is not None:
        changed["citation_edges_enabled"] = cfg.citation_edges_enabled
    if params.citation_budget is not None:
        changed["citation_budget"] = cfg.citation_budget
    if params.citation_top is not None:
        changed["citation_top"] = cfg.citation_top
    if params.n_results is not None:
        changed["n_results"] = cfg.n_results
    if params.fetch_multiplier is not None:
        changed["fetch_multiplier"] = cfg.fetch_multiplier
    if params.budget_tokens is not None or "budget_tokens" in params.model_fields_set:
        changed["budget_tokens"] = cfg.budget_tokens
    if params.per_store_timeout_s is not None:
        changed["per_store_timeout_s"] = cfg.per_store_timeout_s
    if params.hops is not None:
        changed["hops"] = cfg.hops
    if params.hop_terms is not None:
        changed["hop_terms"] = cfg.hop_terms
    if params.hop_budget is not None:
        changed["hop_budget"] = cfg.hop_budget
    if params.stores:
        changed["stores"] = [
            {"name": s.name, "weight": s.weight, "floor": s.floor,
             **({"habit_floor": (s.options or {}).get("habit_floor", 0.0)}
                if any(o.get("name") == s.name and o.get("habit_floor") is not None for o in params.stores) else {})}
            for s in cfg.stores
            if any(o.get("name") == s.name for o in params.stores)
        ]

    return {"ignored": ignored, "ok": True, "changed": changed, "active": len(request.app.state.federation.store_names)}
