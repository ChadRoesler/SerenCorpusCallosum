# SerenCorpusCallosum

**The callosum.** A read-only fan that federates *N* memory stores into one ranked recall surface. Left brain ([SerenLoci](https://github.com/ChadRoesler/SerenLoci) - structured facts) plus right brain ([SerenMemory](https://github.com/ChadRoesler/SerenMemory) - episodic memory) plus however many more you hook in - merged into a single ordered list you can hand to a model.

It owns no store of its own. It remembers nothing. It only fans, floors, and merges what the hemispheres hand back. That read-only-by-construction shape is the whole point: the callosum is glue, not a place data lives.

---

## Why Reciprocal Rank Fusion (and not "just sort by score")

Every store in this family can change its embedder independently - both SerenMemory and SerenLoci ship embedder-migration. The moment two stores run different embedders, their raw distances and scores live in **different, incomparable number spaces**. Sorting a merged list by those scores is comparing apples to a slightly different apple every time someone migrates a model.

So the callosum never reads magnitudes. It reads only each store's **rank ordering** - position 1, 2, 3 within its own results - and merges with Reciprocal Rank Fusion:

``` text
score(hit) = weight_of_store / (k + rank_in_store)      # k = 60
```

That's **embedder-agnostic by construction**: rescale any store's scores however you like, the *order* is untouched, so the merge is untouched. There's a test that proves exactly this (`test_embedder_change_does_not_perturb_order`) - multiply one store's magnitudes by an arbitrary factor and the fused ranking comes out byte-identical.

Two per-store knobs decide how much a store is trusted:

- **`weight`** (per store) - the one cross-store trust lever. Trust facts more than episodes? Give Loci a higher weight.
- **`floor`** (per store) - a relevance floor applied *before* fusion, so "rank 1 of a bag of garbage" can't sneak to the top. Default 0 (trust the store's own ordering); raise toward ~0.3 if a store is noisy.

The federation has more knobs than that (35, every one honoured by `POST /configure` and listed by `GET /stores` as `supported_knobs`): the RRF constant, the fusion mode, the per-store seat quota, the page and the room on it, the edge families and which edges may ride, the hop settings, the fetch sizes and the timeout. [Every knob](#every-knob) lists them. The defaults below are the Nano-floor choices; [SerenProbe](https://github.com/ChadRoesler/SerenProbe) exists to sweep them against a real corpus.

## The gift, in config form

Because SerenMemory is a *protocol*, not a single instance, **one adapter covers every SerenMemory-speaking store.** Adding a memory is a config entry, not a code change:

```yaml
federation:
  stores:
    - name: facts
      type: seren_loci
      url: http://localhost:7422
    - name: episodic
      type: seren_memory
      url: http://localhost:7420
    - name: project-xyz          # spin up a dedicated memory, fan it in:
      type: seren_memory         # same adapter type, zero new code
      url: http://localhost:7430
```

That's the design goal stated plainly: "give me a store for XYZ and wire it in" should be one line in a file.

## Install

```bash
pip install seren-corpus-callosum            # core: just the web stack + httpx
pip install 'seren-corpus-callosum[mcp]'     # + the `search` MCP tool surface
pip install 'seren-corpus-callosum[corp]'    # + OS-trust-store TLS for corp proxies
```

No `[vector]` extra, ever - the callosum embeds nothing, so it never pulls torch. It's the dep-lightest service in the family and has no Python upper bound.

## Run

```bash
seren-corpus-callosum --config seren-corpus-callosum.yaml
# or: python -m seren_corpus_callosum -c seren-corpus-callosum.yaml
```

Defaults to `0.0.0.0:7423` (memory 7420 · margin 7421 · loci 7422 · **callosum 7423**). A missing config is fine - you get a valid service that simply fans across no stores until you add some.

```bash
# Search across all fanned stores - one query, rank-fused results
curl -X POST localhost:7423/search \
  -H 'content-type: application/json' \
  -d '{"query":"cuda runtime","n_results":10}'

# Check health and which stores are being fanned
curl localhost:7423/health
```

## Config

`seren-corpus-callosum.yaml` (all optional - defaults are a working zero-config dev setup).
Env vars (`SEREN_SCC_*`) override the file.

The values shown are the code's defaults (they match `seren-corpus-callosum.yaml.sample`).

```yaml
server:
  host: 127.0.0.1         # beyond loopback needs a bearer (or allow_open_lan: true, on purpose)
  port: 7423
  bearer_token: ""        # or bearer_token_env / bearer_token_keyring - a pointer, not the secret
federation:
  k: 60                   # RRF constant - lower = more aggressive rank weighting
  fusion_mode: rrf        # rrf | rrf_pct | percentile
  min_per_store: 1        # each answering store keeps at least this many seats through the trim; 0 disables
  n_results: 10           # merged hits returned by default
  budget_tokens: null     # a default PAGE size in estimated tokens; set, every search is packed to it instead of trimmed to n_results
  fetch_multiplier: 2     # over-fetch per store (clamped to what the store accepts: Memory takes at most 50)
  per_store_timeout_s: 5.0
  edges_enabled: true     # topic-association edges after the packet (Memory's /by_topic)
  edge_budget: 3
  satellite_edges_enabled: true   # a core's newest satellites and the core it superseded, after the packet
  satellite_budget: 3
  hops: 1                 # retrieval rounds; 2 fans a query expanded with round-1 text (hop_terms 4, hop_budget 5)
  learns: true            # habits and the names tally learn from the questions asked; false holds them where they stand
  stores:
    - name: facts
      type: seren_loci
      url: http://localhost:7422
      weight: 1.0
      floor: 0.0
      token_env: SEREN_LOCI_TOKEN   # the bearer presented TO this store (also token / token_keyring,
                                    # or bearer_token* - same pointers as the server block). A store
                                    # installed with --gen-token 401s without one.
    - name: episodic
      type: seren_memory
      url: http://localhost:7420
      weight: 1.0
      floor: 0.0
tls:
  trust_system_store: false   # true (+ [corp]) for TLS-intercepting corp proxies
```

---

## The API

One route that matters:

```http
POST /search
{ "query": "that CUDA thing on the Xavier", "n_results": 10 }
```

Or ask for a **page** instead of a list. The reader of a packet is a model with a context budget: it reads tokens, not rows.

```http
POST /search
{ "query": "that CUDA thing on the Xavier", "budget_tokens": 1000 }
```

With `budget_tokens` the packet is packed to that many estimated tokens (four characters each, counted on the text a row puts in front of the reader: its content and the satellite it matched through) instead of trimmed to a row count. The per-store ask is sized to fill the page; `min_per_store` seats each store on the page the reader actually sees rather than on a tail below a row count; a row too big for what is left is skipped, not a stop; and the satellite edges, topic edges and hop hits are packed into what is left of the page rather than appended past the trim. `n_results` beside a budget is a second cap on the rows. The response says `budget_tokens` (the page it was packed to, `null` for a row-count packet) and `tokens` (what the packet is estimated to cost, reported either way). Set `federation.budget_tokens` to make every search a page by default; a call's own value always wins.

Every hit comes back with full provenance, so the merge is explainable rather than a black box:

```json
{
  "query": "that CUDA thing on the Xavier",
  "hits": [
    {
      "store": "facts",          "id": "…",
      "content": "…",
      "score": 0.0161,            "store_rank": 1,
      "base_relevance": 0.84,
      "native_score": 1.0,        "raw_distance": null,
      "metadata": {}
    }
  ],
  "budget_tokens": null,
  "tokens": 212,
  "stores_searched": ["facts", "episodic"],
  "failed": [],
  "skipped": []
}
```

`score` is the cross-store RRF number it was ranked by; `store_rank` / `base_relevance` / `native_score` / `raw_distance` tell you where it came from and why it placed where it did.

Three lists say what the fan actually did, because a timeout and "knows nothing" are different facts:

- `stores_searched` - the stores that **answered** this call. An empty answer is still an answer.
- `suggest` - where to look next: a short list of `{tool, args, why}`, each built only from something this call saw (a store that did not answer, a fact marked to recheck, a core at odds with a fact, a row that was replaced, a question that was a fact's own name, more episodes behind a core than came along, a row that keeps pictures, nothing found at all). At most four, usually empty, and it costs no call.
- `failed` - stores that were fanned and did not answer, each with why (`timeout after 5.00s`, `ConnectionError: refused`, `HTTPStatusError: 401 ...`). Their hits are missing from the packet. A slow or down store degrades the result, it never takes the call down with it - but the response says so.
- `skipped` - stores never bound at all (a config error such as an unknown `type`).

`GET /health/stores` keeps the running tally per store (latency, success rate, last error); it survives `POST /configure` and store changes.

### A core and its surroundings

Long-term in SerenMemory is a **core and its surroundings**: recall returns cores, and each core hit carries `metadata.surroundings` - how many satellites (supporting episodes, with dates) stand behind it, when the latest landed, what it superseded and what superseded it. With `satellite_edges_enabled` (the default) the fan asks Memory for those inline and appends the newest satellites, and the superseded core, **after** the ranked packet as marked edges:

```json
{ "store": "episodic", "id": "…", "content": "the episode", "score": 0.0, "store_rank": 1,
  "metadata": { "source": "satellite-edge", "edge_of": "<core id>", "core_id": "<core id>",
                "kind": "satellite", "created_at": 1758600000.0 } }
```

`source` is `satellite-edge` or `supersedes-edge`; `edge_of` names the core. Edges score 0.0 and never compete for the packet's slots. The budget is shared round-robin across the packet's cores, newest satellite first, so one well-evidenced core cannot crowd the rest out. Topic edges (`source: topic-edge`) come after them and never repeat one. Turned off, the counts stay on the core and nothing is appended; set `options.with_surroundings: false` on the store to spare a Memory its long-tier read as well.

Plus `GET /` (service info + the stores it's fanning) and `GET /health`.

### Dynamic runtime configuration (`POST /configure`)

Federation parameters can be tuned at runtime without a restart:

```http
POST /configure
{
  "k": 30,
  "fusion_mode": "rrf_pct",
  "min_per_store": 3,
  "edges_enabled": true,
  "edge_budget": 3,
  "satellite_edges_enabled": true,
  "satellite_budget": 3,
  "n_results": 25,
  "budget_tokens": 1000,
  "fetch_multiplier": 4,
  "per_store_timeout_s": 10.0,
  "stores": [
    {"name": "facts", "weight": 2.0, "floor": 0.1}
  ]
}
```

All fields are optional - only supplied fields are changed (`budget_tokens: 0` clears the default page). The live Federation is
rebuilt immediately so the next `/search` picks up the new values. Per-store
overrides mutate `weight`/`floor` on matching stores; an unknown store name
returns 404, an invalid `fusion_mode` returns 422.

### What it has learned (`GET /learned`, `POST /learned`)

The Callosum learns two things from the questions it is asked: each store's **habit** (how close its best hit usually comes, which a store's `options.habit_floor` reads to set a far row aside) and the **names tally** (which names are on nearly everything, and so say nothing). Both start empty, need about twenty questions a store before they do anything, and are kept across a restart in `learned-state.json` beside the config file (`state_path` moves it, or turns it off).

A copy of a house, stood up to try a setting on, has copies of the stores and a Callosum that has learned nothing. Asked a test's questions, it sits idle for the first twenty and then judges the house by a habit learned from the test, which is better put than what a person asks in the middle of work. So what a Callosum has learned can be read, and handed to another:

```http
GET  /learned     what this Callosum has learned
POST /learned     take what another one learned
```

`GET /learned` answers with each store's habit and the names tally:

```json
{
  "shape": 1,
  "fit": {
    "episodic": { "type": "seren_memory", "embedder": "sentence-transformers/all-MiniLM-L6-v2",
                  "bests": [0.41, 0.38, 0.52], "asked": 192, "warm": true, "usual": 0.40, "spread": 0.10 }
  },
  "names": { "rows": [["garden", "garden/soil"], ["kitchen"]] }
}
```

`bests` is the habit itself: the store's best-hit distance for each of its recent questions (the last 256 at most). `type` and `embedder` say what kind of store it is and which embedder those distances were measured under; `asked`, `warm`, `usual` and `spread` are the summary `GET /stores` shows.

`POST /learned` takes the same thing, under the names THIS Callosum knows its stores by:

```http
POST /learned
{
  "fit":   { "copy-of-episodic": { "bests": [0.41, 0.38, 0.52], "embedder": "sentence-transformers/all-MiniLM-L6-v2" } },
  "names": { "rows": [["garden", "garden/soil"], ["kitchen"]] },
  "replace": true
}
```

- Two Callosums need not call a store the same thing. The sender renames each habit to the receiver's store of the same `type`.
- What is taken **replaces** what was there, for each store sent and for the tally when one is sent. `"replace": false` adds to it.
- A habit is **refused** when it names an embedder that is not the one this Callosum's store runs: distances are in the embedder's own units, and one learned under another would judge by the wrong yardstick. Names are compared by their last part, so a hub name and a folder holding the same model agree. With no embedder named on either side there is nothing to compare, and it is taken.
- The answer says which stores were `loaded`, which were `skipped` and why, and how many tally rows were taken (`names_rows`).
- It is saved like anything learned here, so it is still there after a restart.

**`learns`.** `federation.learns: false` (or `POST /configure {"learns": false}`) holds the habits and the tally where they stand: nothing asked moves them. It is on by default, which is right for a house. Off is for a Callosum under test, so that every question of a run, and every setting of a sweep, is judged by the same habit: the one it was handed. `GET /stores` reports it. [SerenProbe](https://github.com/ChadRoesler/SerenProbe) does the reading, the renaming and the holding still for a corpus that names a `LiveHabitUrl`.

---

## Reference

Everything this service takes and answers, in one place. `tests/test_readme_names_everything.py` fails when a config field or a route is missing from this file or from `seren-corpus-callosum.yaml.sample`, so the list cannot fall behind the code again.

### Every knob

These are the keys of the `federation:` block, and what `POST /configure` takes at runtime under the same names. `GET /knobs` serves this list from the running service, with what each is set to now and what the yaml would bring back after a restart. There are 35.

| knob | default | what it does |
| --- | --- | --- |
| `n_results` | `10` | How many merged hits a search returns when the caller does not say. |
| `budget_tokens` | none | The token knob. Set, every search that brings no budget of its own is packed to about this many tokens (the ranked hits and their addenda, filled until the page is full) instead of cut at n_results rows. Empty keeps the row count. A caller's own budget_tokens always wins. |
| `fetch_multiplier` | `2` | Each store is asked for n_results times this, so the merge has candidates to choose from. |
| `per_store_timeout_s` | `5.0` | A store slower than this many seconds is skipped for that one call; the others still answer. |
| `fusion_mode` | `rrf` | How stores are merged. rrf reads only each store's rank order, so it is right even when the stores use different embedders; rrf_pct and percentile also read the scores, as a common currency across N stores. |
| `k` | `60` | The RRF damping constant: a hit is worth weight / (k + rank). Lower lets rank 1 dominate, higher flattens the ranks so rank 1 and rank 5 count nearly the same. 60 is the textbook value. |
| `min_per_store` | `1` | Every store that answered keeps at least this many of its top hits through the final trim, so the packet stays a briefing (a fact and a scar) instead of all one kind. 0 is pure top-n. |
| `edges_enabled` | `true` | After the merge, a few entries that share a topic TAG with the packet are appended, marked topic-edge: the scar the wording buried. Off means a pure vector fan. |
| `edge_budget` | `3` | How many topic edges may be appended. They ride after the n_results packet, never in its slots. |
| `satellite_edges_enabled` | `true` | A long-term core in the packet brings its newest satellites (the dated episodes behind it) and the core it superseded, marked satellite-edge / supersedes-edge, after the ranked hits. |
| `satellite_budget` | `3` | How many satellite entries may be appended in all, shared round-robin across the packet's cores so one busy core cannot take them all. A count: it is the cap on a row-count packet, and on a page whose satellite_share is 0. |
| `satellite_share` | `0.25` | On a page, the fraction of it a core's episodes may take. They are given room: the lowest-ranked rows give up exactly what the episodes cost, so a bigger page brings more of them, and an episode already shown on its core's row is not repeated. 0 keeps them to whatever the page has left, up to satellite_budget. Never more than half a page, reasons included. |
| `satellite_share_from` | `250` | The share grows with the page. A page of this many tokens or fewer gets none of it and is packed as at satellite_share 0: on a small page, room for episodes is room taken from rows it cannot spare. 0 draws no such line. |
| `satellite_share_full` | `750` | A page of this many tokens or more gets the whole satellite_share; between satellite_share_from and this, the share grows in a straight line. 0 gives the whole share at every size. |
| `satellite_top` | `5` | Only the top this-many cores of the packet bring their episodes; a core further down is less likely to be what was asked about. 0 lets every core in the packet bring them. |
| `satellites_per_core` | `5` | How many episodes Memory is asked to hand over for each core. A Memory from before 24 Nov 2026 sends three whatever is asked. |
| `satellite_order` | `recent` | Which of a core's episodes come first. recent: the newest. match: the ones that matched the question, nearest first, then the newest. A Memory from before 24 Nov 2026 sends the newest whatever is asked. |
| `name_budget` | `0` | How many episodes a fact may bring by its NAME: its project and key are asked of the stores that keep topics, the way a memory's tags already are, and what is tagged with them is appended, marked name-edge and saying which fact brought it. 0 brings none. Exact tags only, so it finds something only where topics name things. |
| `edge_rows` | `all` | Which rows the topic edges radiate from. all: every row's tags are asked of the stores, as ever. subject: only the rows that are on the subject, by agreement (its tags name one of the other store's first rows) or by strength (it sits as near the question as its store's usual best). A store with no habit yet radiates as before. |
| `name_share` | `0.15` | A name on more than this share of the rows the Callosum has lately handed out is taken to be on everything here (an install's own name, its person's) and the stores are not asked by it. 0.15 suits an install about many things. A store about ONE thing wants it higher, or its own subject is silenced once it warms up. 1.0 is never. |
| `edge_order` | `count` | How the stores are asked to rank what a tag (or name) lookup finds. count: most shared tags, then the nearest to the question (shipped). rarity: the shared tags weighed by how rare each is in that store, times nearness. A store from before the field sends its own order. |
| `edge_witness` | `false` | Hold a fact found on ONE word out of its key to a second witness, both ways round: the packet's tags go to the fact store one set per memory, a lone word rides only if the fact is near the question, and a fact agrees with the lead memories only on a name that names it. Off: every fact a lookup finds may ride, as shipped. |
| `witness_share` | `0.5` | With edge_witness (and edge_rows subject): how much of a chamber's or a key's own words it takes to name it. 0.5 is half. Lower lets one word of a three-word key stand; 1.0 wants them all. |
| `name_near` | `0.0` | How near the question a thing must sit, in spreads inside its store's usual best answer, for nearness to vouch for it (a lone word under edge_witness, a row under edge_rows subject). 0 is as near as usual; negative is looser. |
| `name_strong` | `1.0` | How far inside its store's usual best answer a fact must sit, in spreads, to ask by its name with nothing shared (name_budget). Lower lets more facts ask. |
| `edge_said` | `false` | Topic and name edges follow only a tag or a name the question itself says (its words or a plural, never a spelling slip). A tag borrowed from a returned row, or a word out of a fact's key, that the question never said is not asked. Off: every tag on the packet's rows is asked, as shipped. |
| `edge_words` | `0.0` | The share of the question's words (0 to 1) a row must hold to ride as a topic or name edge. 0.25 is a quarter. 0: any tagged row rides, as shipped. |
| `edge_words_other` | `false` | Count edge_words over the question's OTHER words: the tag or name a row was found by is left out, so a project's name said in a short question is not the whole share by itself. Off: every word of the question counts. |
| `learns` | `true` | Whether each store's habit and the names tally learn from the questions asked. On for a house. Off freezes both where they stand, so every question of a run, and every setting of a sweep, is judged by the same habit: the one handed over with POST /learned, when the Callosum under test is a copy. |
| `citation_edges_enabled` | `true` | A fact in the packet brings the facts it rests on (its Loci citations, the skyways), as they read now, marked citation-edge, after the satellites: the reason a fact holds, handed over with it. |
| `citation_budget` | `3` | How many cited facts may be appended in all, shared round-robin across the packet's facts so one fact resting on many cannot take them all. |
| `citation_top` | `5` | Only the top this-many facts of the packet bring their reasons; a fact further down is less likely to be what was asked about. 0 lets every fact in the packet bring them. On a page the reasons are given room: the lowest-ranked rows give up exactly what the reasons cost. |
| `hops` | `1` | Retrieval rounds. 1 is one pass. 2 lifts bridge terms from what round one found and fans them again, which reaches an answer that shares no word with the question. Costs a second fan; never on by accident. |
| `hop_terms` | `4` | How many bridge terms are lifted from round one to query round two (no model in the loop, just tokens). |
| `hop_budget` | `5` | How many hop hits may be appended, after the packet and the edges. |

### Each store

One entry under `federation.stores`. `POST /configure` can change `weight`, `floor` and `habit_floor` on a store by name.

| field | default | what it does |
| --- | --- | --- |
| `name` | required | The store's label in every hit's provenance, and the tie-break order. Unique. |
| `type` | required | Which adapter speaks to it: `seren_memory` or `seren_loci`. |
| `url` | required | The base URL of the store's HTTP API. |
| `weight` | `1.0` | Cross-store trust: this store's ranks are multiplied by it in the merge. The one lever that says one store's opinion counts for more than another's. |
| `floor` | `0.0` | Hits under this base relevance are dropped before the merge, so a store cannot win rank 1 with garbage. 0 trusts the store's own ordering; ~0.3 for a noisy one. |
| `enabled` | `true` | Off keeps the entry but takes the store out of the fan. |
| `token_env` | empty | The NAME of an env var holding the bearer this Callosum presents TO the store. A store installed with a token answers 401 without one, and the search then reads as "that store knows nothing". |
| `token_keyring` | empty | The same bearer, as `service/username` in the OS keychain. |
| `token` | empty | The same bearer written inline: the escape hatch. Precedence is inline, then keyring, then env. |
| `options` | `{}` | Extras for the adapter. `habit_floor`: rows sitting more than this many spreads past the store's usual best hit are set aside, and ride only if the packet has room (0, the default, sets nothing aside). `with_surroundings: false` on a `seren_memory` store spares it the long-tier read when satellite edges are off. `max_n` caps what the store is asked for. |
| `managed` | `false` | Set by the service on a store added from the viewer: it lives in the runtime overlay and can be removed there. Not something to write by hand. |

### The rest of the file

| field | default | what it does |
| --- | --- | --- |
| `server.host` | `127.0.0.1` | The address it listens on. Beyond loopback it needs a bearer, or `allow_open_lan`. |
| `server.port` | `7423` | The port. |
| `server.bearer_token_env` | empty | The NAME of an env var holding the token callers must present. Empty across all three pointers means no auth. |
| `server.bearer_token_keyring` | empty | The same token, as `service/username` in the OS keychain. |
| `server.bearer_token` | empty | The same token inline: the escape hatch. |
| `server.allow_open_lan` | `false` | Written consent to listen beyond loopback with no token. Without it that combination refuses to start. |
| `tls.trust_system_store` | `false` | Route outbound TLS through the OS trust store, for a box behind an intercepting proxy. Needs the `[corp]` extra. |
| `state_path` | `learned-state.json` beside the config | Where each store's habit and the names tally are kept across a restart. `off` or `""` keeps nothing. `SEREN_SCC_STATE_PATH` wins. |
| `home_project` | none | The Sky viewer's home project: the one drawn in the warm hue and stood next to the shared ones. |
| `updates.enabled` | `true` | Ask the package index whether a newer release exists and report it on `GET /`. It never upgrades itself. |
| `updates.check_interval_hours` | `6` | How long an answer is cached. The lookup is never in the request path. |
| `updates.allow_prerelease` | `false` | Offer release candidates too. |
| `updates.index_url` | PyPI's JSON API | Where to ask. Change it for a private index. |

Two more are filled in by the loader and are not yaml keys: `runtime_stores_path` (where stores added from the viewer are kept, a sibling of the config file; `SEREN_SCC_RUNTIME_STORES` moves it) and `config_path` (the yaml that was read, which `GET /knobs` reads again to show what a restart would bring back).

### Every route

| route | what it does |
| --- | --- |
| `GET /` | What this is, its version, the stores it fans, and whether a newer release exists. |
| `GET /health` | Liveness. |
| `GET /health/stores` | The running tally per store: latency, success rate, last error. It survives `POST /configure` and store changes. |
| `POST /search` | The fan: one question to every store, merged by rank. Takes `query`, and `n_results` or `budget_tokens`. |
| `POST /configure` | Change knobs on the running service. Only what is sent changes, and it stays until the next restart. |
| `GET /stores` | The stores and their status, every knob's current value, `supported_knobs`, each store's habit, the names tally, and where learned state is kept. |
| `POST /stores` | Add a store at runtime. It goes in the runtime overlay, never in the hand-written yaml. |
| `DELETE /stores/{name}` | Remove a store that was added at runtime. One from the yaml is refused. |
| `GET /knobs` | Every knob with its default, what it does, what it is set to now and what the yaml holds, and where the config came from. |
| `GET /learned` | What this Callosum has learned: each store's habit and the names tally. |
| `POST /learned` | Take what another Callosum learned. |
| `GET /sky` | Both halves in one picture for the viewer: Loci's city and Memory's map, fetched through the same stores with the same bearers. |
| `GET /viewer` | The Bridge viewer. Its bundled scripts are served under `/viewer/vendor/`. |

## Tests

| Test file | What it covers |
| --- | --- |
| `tests/test_app.py` | 5 tests - HTTP search route, health/root, bearer auth, unknown-store survival, config loading from defaults/env |
| `tests/test_federation.py` | 9 tests - fan across stores, dead/slow store graceful degradation, per-store floor, weight-based ranking, unknown-store skip, empty config, a store's bearer spelled the family way |
| `tests/test_fusion.py` | 28 tests - RRF fusion, embedder-agnostic ranking, percentile/rrf_pct modes, authority margin, exact-key promotion, per-store quota/min_per_store |
| `tests/test_edges.py` | 7 tests - topic-association edges appended after fusion, edge budget cap, disabled mode, Loci skipped (no topics), failure degrades gracefully |
| `tests/test_honest_fan.py` | 13 tests - the over-fetch clamped to what a store accepts; `stores_searched` = answered and `failed` names who did not with why (route and MCP tool); the health record survives /configure and store changes; a new timeout reaches the transport; satellite and superseded-core edges (order, budget, round-robin, dedup against topic edges, off = stripped) |
| `tests/test_adapters.py` | 6 tests - SerenMemory + SerenLoci adapter response mapping, search-path override, dispatch by type, empty/missing hits safe |
| `tests/test_stores.py` | 10 tests - stores endpoint, bridge viewer, add/delete managed stores, unknown-type rejection, duplicate rejection, blank-field rejection, base-store delete refused, missing 404 |
| `tests/test_overlay.py` | 5 tests - runtime overlay load/add/remove, corrupt overlay degrades to empty, env override |
| `tests/test_mcp_mount.py` | 2 tests - MCP mount requires federation, succeeds and exposes session manager |
| `tests/test_mcp_tools.py` | 4 tests - MCP search tool returns full provenance, surfaces skipped stores, default n_results |
| `tests/test_configure.py` | 9 tests - federation-level knobs (k, fusion_mode, authority, edges, n_results, fetch, timeout), per-store weight/floor overrides, unknown store → 404, invalid fusion_mode → 422, empty body, partial updates keep untouched fields, bearer auth enforced |
| `tests/test_exposure_is_wired.py` | 3 tests - a host beyond loopback with no bearer refuses to start |

```bash
pytest tests/
```

## The family

| Service | Role | Port |
| --- | --- | --- |
| [SerenMemory](https://github.com/ChadRoesler/SerenMemory) | right brain - episodic, consolidated memory | 7420 |
| [SerenLoci](https://github.com/ChadRoesler/SerenLoci) | left brain - keyed, deterministic facts | 7422 |
| **SerenCorpusCallosum** | **the fan over all of them** | **7423** |

## License

AGPL-3.0-or-later.
