"""
seren_corpus_callosum.routes.search
════════════════════════════════════════════════════════════════════════

POST /search - the one route that matters. Hands the query to the Federation
on app.state, gets back the RRF-merged ranking, and flattens each FusedHit
into the wire shape with full provenance. Deliberately the same route name
the whole family uses, so the callosum presents the exact interface it
consumes.
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Request

from ..models.schemas import FailedStore, FusedHitOut, SearchRequest, SearchResponse, SkippedStore, Suggestion
from ..suggest import suggest

router = APIRouter(tags=["search"])


@router.post("/search")
async def search(request: Request, req: SearchRequest = Body(...)) -> SearchResponse:
    fed = request.app.state.federation
    report = await fed.search_report(req.query, n_results=req.n_results,
                                     budget_tokens=req.budget_tokens)
    fused = report.hits
    hits = [
        FusedHitOut(
            store=f.hit.store,
            id=f.hit.id,
            content=f.hit.content,
            score=f.rrf_score,
            store_rank=f.store_rank,
            base_relevance=f.hit.base_relevance,
            native_score=f.hit.native_score,
            raw_distance=f.hit.raw_distance,
            metadata=f.hit.metadata,
        )
        for f in fused
    ]
    return SearchResponse(
        query=req.query,
        hits=hits,
        budget_tokens=report.budget_tokens,
        tokens=report.tokens,
        stores_searched=report.answered,
        failed=[FailedStore(name=n, reason=r) for n, r in report.failed],
        skipped=[SkippedStore(name=n, reason=r) for n, r in report.skipped],
        suggest=[Suggestion(**x) for x in suggest(req.query, [h.model_dump() for h in hits], report.failed,
                                                  getattr(fed, "store_kinds", {}))],
    )
