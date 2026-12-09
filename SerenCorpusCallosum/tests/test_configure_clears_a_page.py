"""
A page can be un-set (8 Dec 2026).

budget_tokens is the default page a search is packed to; no page is null. The
/configure route cleared it on 0 and read a null as "not sent", so a caller
that put a Callosum back the way GET /stores had described it (null) left the
page on. Pinned here:

- a page that is set is reported
- a body that does not name it leaves it alone
- a null that was sent clears it, and says so
- 0 clears it, as it always did
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from seren_corpus_callosum.app import create_app
from seren_corpus_callosum.config import load_config


def test_a_page_is_cleared_by_zero_and_by_a_null_that_was_sent(tmp_path):
    app = create_app(load_config(str(tmp_path / "nope.yaml")))
    with TestClient(app) as c:
        page = lambda: c.get("/stores").json()["budget_tokens"]   # noqa: E731
        assert page() is None, "as shipped there is no page"
        assert c.post("/configure", json={"budget_tokens": 3000}).json()["changed"] == {"budget_tokens": 3000}
        assert page() == 3000

        r = c.post("/configure", json={"n_results": 10})
        assert r.status_code == 200 and "budget_tokens" not in r.json()["changed"]
        assert page() == 3000, "not named, not touched"

        assert c.post("/configure", json={"budget_tokens": None}).json()["changed"] == {"budget_tokens": None}
        assert page() is None, "a null that was sent is an answer, not a silence"

        c.post("/configure", json={"budget_tokens": 3000})
        assert c.post("/configure", json={"budget_tokens": 0}).json()["changed"] == {"budget_tokens": None}
        assert page() is None, "and 0 clears it, as before"
