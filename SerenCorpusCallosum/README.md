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

Two per-store knobs decide how much a store is trusted (the federation has 35 of its own, listed under [Every knob](#every-knob); `GET /stores` lists the ones `POST /configure` honours as `supported_knobs`):

- **`weight`** (per store) - the one cross-store trust lever. Trust facts more than episodes? Give Loci a higher weight.
- **`floor`** (per store) - a relevance floor applied *before* fusion, so "rank 1 of a bag of garbage" can't sneak to the top. Default 0 (trust the store's own ordering); raise toward ~0.3 if a store is noisy.

---

## Implementation architecture

### Federation engine

The `Federation` class owns the fan-out. On a search request it:

1. **Fans out** - dispatches the query to every active store in parallel, each via its adapter, with a per-store timeout.
2. **Floors** - discards hits whose `base_relevance` is below the store's configured floor *before* ranking.
3. **Ranks** - sorts each store's survivors by native score descending, assigns rank order.
4. **Fuses** - applies RRF across all stores: `Σ weight / (k + rank_in_store)`.
5. **Ranks by rank and weight only.** The authority margin that used to sit here (a clearly-confident store's top hit promoted to lead) was removed on 7 Nov 2026: measured in Probe's harness across 1,152 knob combinations on five corpora, it never changed a packet, because 1/(1+d) squeezes MiniLM's useful range into 0.45 to 0.59 and no store ever looks confident. A config or `/configure` body that still names `authority_margin` is warned about and the key ignored (`/configure` answers with it under `ignored`).
6. **Truncates** - returns the top `n_results`; or, with `budget_tokens` (the request's, else `federation.budget_tokens`), **packs a page**: every row that fits in that many estimated tokens, in fused order, `min_per_store` seating each store on the page, an oversize row skipped rather than ending the page, and the edges and hop hits below packed into what is left. The response reports `budget_tokens` and the packet's estimated `tokens`.

A slow or down store degrades the result but never takes the call down with it - and the response says so: `stores_searched` is the stores that answered (an empty answer counts), `failed` names each store that was fanned and did not answer with why (timeout, refused, an HTTP error), and `skipped` is a store that was never bound (a config error). A timeout and "knows nothing" are different facts.

**Where to look next.** Every answer also carries `suggest`: a short list of `{tool, args, why}`, each built only from something this call saw, never a guess. A store that did not answer (the packet is one-sided, and which side), a fact marked to recheck, a core a check found at odds with a fact, a row that was replaced, a question that was a fact's own name (`get_fact` is exact and cheaper), a core with more episodes behind it than came along (`get_satellites`), a row that keeps pictures (`look_at_memory`, `look_at_fact`: the Callosum hands back a picture's pointer and serves no bytes), and nothing found at all. At most four, most pressing first, and usually empty. It changes no ranking and costs no call: it is read off the packet in hand. A fact row that is marked to recheck also says so itself (`metadata.recheck`).
7. **Satellite edges** - a SerenMemory core hit carries `metadata.surroundings` (satellite count, what it superseded); its newest satellites and the superseded core are appended after the packet as marked edges (`source: satellite-edge` / `supersedes-edge`, `edge_of` = the core, score 0.0), budget `satellite_budget` shared round-robin across the packet's cores, before the topic edges. On a page (a search with `budget_tokens`) they are given room instead of a count: up to `satellite_share` of the page (a quarter), which grows with the page, none at or under `satellite_share_from` tokens (250) and all of it from `satellite_share_full` (750), for the top `satellite_top` cores (5), `satellites_per_core` each (5), `satellite_order` `recent` or `match`. Measured at four page sizes on two sets: no size scored under the old count, and on a 1,000-token page the questions answered by an episode went from 0.62 to 0.81 on one set and from 0.50 to 0.83 on the other. The over-fetch each store is asked for is clamped to what its contract accepts (Memory: 50).
8. **The episode is the row** (Memory store option `episode_rows`, 30 Oct 2026). When Memory lifted a core in on the strength of an episode (`matched_via`), the row the reader gets is the episode's text, the 40 tokens that matched, and the core by id (`metadata.row: episode`, `core_id`, `core_tokens`; the hit's id stays the core's, so `get_memory` and the graders still find it). The core's 200-token retelling is asked for, not read first: on a persona store a 1,000-token page held four or five fat cores with the matching episode buried in metadata, 8 of 33 hard misses on one real store's set. Off by default until Probe's harness has scored it beside the old shape; `options: {episode_rows: true}` on the Memory store turns it on, and `row_cost` then counts the episode alone.

### Adapter layer

Each store type has a corresponding adapter class. Adapters translate the store's native response shape into a uniform `StoreHit`:

| Adapter | Store type | What it does |
| --- | --- | --- |
| `SerenMemoryAdapter` | `seren_memory` | Calls `POST /search` on the memory service, maps `content`/`score`/`metadata` into hits |
| `SerenLociAdapter` | `seren_loci` | Calls `POST /search` on the loci service, maps `content`/`score`/`metadata` from the fact's `value` and `why` |

One adapter covers every store that speaks the same protocol - adding a SerenMemory-speaking store is a config entry, not a code change.

### Overlay system

Stores come from two sources merged at startup:

- **Base stores** - declared in the hand-authored yaml config. Config-owned; the Bridge UI won't delete them (it points you back at the file instead).
- **Managed stores** - added via the Bridge viewer's **+ Add store** form, persisted in a separate `runtime-stores.json` **overlay** file. Removable from the UI with the **✕** button.

Base always wins a name collision, so the overlay can never quietly shadow something you hand-wrote. The overlay path defaults to a sibling of the config file; override with `SEREN_SCC_RUNTIME_STORES` env var.

### Learned state across a restart

The Callosum learns two things from its own traffic: each store's habit (how close its best hit usually comes, which `habit_floor` and the "unusually close" ruler read) and the names tally (which names are on nearly everything, and so say nothing). Both start empty, and need about 20 questions per store and 200 rows before they do anything, so they are kept across a restart.

By default they are kept in `learned-state.json` beside the config file, the way the runtime overlay sits beside it. To put them elsewhere, or keep nothing, set `state_path` at the top level of the yaml (or `SEREN_SCC_STATE_PATH`, which wins):

```yaml
state_path: /var/lib/seren/callosum-learned.json   # somewhere else
# state_path: off                                  # keep nothing ("" works too)
```

With no config file (a config built in code, tests), nothing is kept.

The file is one small JSON snapshot, written atomically, at most every two minutes and only when something new was learned, and again on shutdown. It is read back at start; a missing, unreadable or older-shaped file is a cold start, never a crash. A store's habit comes back only if the store still has the same `url`.

**A habit follows its store's embedder.** Distances are in the units of the embedder that made them, so a habit learned under one embedder is wrong for another. Each store is asked which embedder it runs (`GET /` on the store: Memory's `embedding_model`, Loci's `embedder`) at start and every two minutes, whether or not anything is kept, and the name is saved with the habit. A store that names a different embedder than its habit was learned under has that habit forgotten and learned again from the next questions. A store that cannot be reached, or names no embedder, changes nothing.

`GET /stores` reports all of it under `learned`: the path, whether it was loaded and when, when it was last saved, and per store its `embedder` and `habit_reset_at`.

### Handing what was learned to another Callosum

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

### Edges system (optional)

When `edges_enabled: true`, the federation appends topic-association edges after fusion. For each hit in the fused list, the edges system looks up topically related entries from *other* stores and appends them as additional results (up to `edge_budget`). This surfaces cross-store connections - a Loci fact about a project's coding convention might pull in a Memory entry about a related discussion.

Edges are purely additive: they never replace or re-rank the fused list, only extend it. A disabled edges config or a store that doesn't support topic queries degrades gracefully.

---

## Dynamic runtime configuration

Federation parameters can be tuned at runtime without a restart via `POST /configure`:

```http
POST /configure
{
  "k": 30,
  "fusion_mode": "rrf_pct",
  "min_per_store": 3,
  "edges_enabled": false,
  "edge_budget": 0,
  "n_results": 25,
  "budget_tokens": 1000,
  "fetch_multiplier": 4,
  "per_store_timeout_s": 10.0,
  "stores": [
    {"name": "facts", "weight": 2.0, "floor": 0.1}
  ]
}
```

All fields are optional - only supplied fields are changed. The live Federation is rebuilt immediately so the next `/search` picks up the new values. Per-store overrides mutate `weight`/`floor` on matching stores; an unknown store name returns 404, an invalid `fusion_mode` returns 422.

---

## The Sky

The viewer's **Sky** tab puts both hemispheres in one picture. Loci's city is
on the ground: a tower per project, a floor per fact, and skyways where one
fact rests on another. Memory's nebula is its night sky: every core and
satellite, placed by what it means. `GET /sky` (read-only) fetches the two maps
through the stores this callosum already fans, with their own bearers: Loci's
`GET /city` and Memory's `GET /long/map`, the first enabled store of each kind.
A store that can't be reached leaves its half empty and `failed` says why.

The city stands the shared towers first (`*`, then `seren`). One more project
can be set apart beside them, in a warm hue of its own: name it with
`home_project` at the top level of the yaml (or `SEREN_SCC_HOME_PROJECT`).
Blank, the default, sets none apart. `GET /sky` carries it as `home_project`.

The Sky also does what the callosum does. Ask a question and it runs the same
`/search` as the Search tab: the facts that answer light up in the city, the
memories that answer flare in the sky, and light runs between every fact and
every memory in the answer. Short- and near-term hits aren't in the sky, and
the answer says how many there were. Its 3D library (three.js r159, MIT) is
vendored in `viewer/vendor/` and served under `/viewer/` like the page.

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
| `tests/test_federation.py` | 9 tests - fan across stores, dead/slow store graceful degradation, per-store floor, weight-based ranking, unknown-store skip, empty config |
| `tests/test_fusion.py` | 28 tests - RRF fusion, embedder-agnostic ranking, percentile/rrf_pct modes, per-store quota/min_per_store |
| `tests/test_edges.py` | 7 tests - topic-association edges appended after fusion, edge budget cap, disabled mode, Loci skipped (no topics), failure degrades gracefully |
| `tests/test_adapters.py` | 6 tests - SerenMemory + SerenLoci adapter response mapping, search-path override, dispatch by type, empty/missing hits safe |
| `tests/test_stores.py` | 10 tests - stores endpoint, bridge viewer, add/delete managed stores, unknown-type rejection, duplicate rejection, blank-field rejection, base-store delete refused, missing 404 |
| `tests/test_overlay.py` | 5 tests - runtime overlay load/add/remove, corrupt overlay degrades to empty, env override |
| `tests/test_mcp_mount.py` | 2 tests - MCP mount requires federation, succeeds and exposes session manager |
| `tests/test_mcp_tools.py` | 4 tests - MCP search tool returns full provenance, surfaces skipped stores, default n_results |
| `tests/test_honest_fan.py` | 13 tests - the over-fetch clamped to what a store accepts; stores_searched = answered and `failed` with why (route and MCP tool); the health record survives /configure and store changes; a new timeout reaches the transport; satellite and superseded-core edges |
| `tests/test_suggest.py` | 17 tests - `suggest`: nothing for an ordinary packet; one shape per observation; most pressing first and never more than four; on the route and the MCP tool through the real fan |
| `tests/test_exposure_is_wired.py` | 3 tests - a host beyond loopback with no bearer refuses to start |
| `tests/test_configure.py` | 9 tests - federation-level knobs (k, fusion_mode, edges, n_results, fetch, timeout), per-store weight/floor overrides, unknown store → 404, invalid fusion_mode → 422, empty body, partial updates keep untouched fields, bearer auth enforced |

```bash
pytest tests/
```

---

## The family

| Service | Role | Port |
| --- | --- | --- |
| [SerenMemory](https://github.com/ChadRoesler/SerenMemory) | right brain - episodic, consolidated memory | 7420 |
| [SerenMargin](https://github.com/ChadRoesler/SerenMargin) | private notes-to-self (opt-in) | 7421 |
| [SerenLoci](https://github.com/ChadRoesler/SerenLoci) | left brain - keyed, deterministic facts | 7422 |
| **SerenCorpusCallosum** | **the fan over all of them** | **7423** |

## License

AGPL-3.0-or-later.
