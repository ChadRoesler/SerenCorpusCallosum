"""
seren_corpus_callosum.learned
════════════════════════════════════════════════════════════════════════

What the Callosum learns from its own traffic, kept across a restart
(design note, 30 Nov 2026).

Two things are learned from every question and nothing else: each store's habit
(fit.py: the distances of its recent best hits, which the set-aside and the
"unusually close" ruler read) and the names tally (names.py: which names are on
nearly everything). Both used to start empty at every start, so after a deploy
the set-aside sat idle until each store had answered WARM questions, and the
tally called nothing common for its first WARM rows.

Both are written to one small JSON snapshot, by default `learned-state.json`
beside the config file (the way the runtime overlay sits beside it); with no
config file, or `state_path` set to "" or off, nothing is kept:

- atomically (a temp file beside it, then replaced), so a crash mid-write
  leaves the last good snapshot;
- at most every SAVE_EVERY_S seconds, and only when something was learned since
  the last save; and once more on shutdown;
- bounded: the habit keeps its own window per store and the tally its window of
  rows. The tally's rows are kept, not only its counts, because a window can
  only slide off a row it still holds.

At start the snapshot is read back. A missing file is a cold start; one that
is unreadable, or of another shape, is ignored with a log line, never a crash.
A store's habit is restored only while the store it was learned from still has
the same url: a store moved to another address is a different store, and starts
cold.

THE EMBEDDER FINGERPRINT. A habit is a run of distances, and distances are in
the units of the store's embedder: swap the embedder and every distance moves,
so the old habit would judge the new distances by the wrong yardstick. A store
says which embedder it runs at its root (GET /: Memory as "embedding_model",
Loci as "embedder"); that name is the store's fingerprint, kept with its habit
in the snapshot. Each store is asked once at start and again on every save tick,
whether or not a snapshot is kept, because the common case is a store restarted
with a new embedder while the Callosum stays up. When a store names a different
embedder than the one its habit was learned under, that habit is forgotten and
learned again. A store that cannot be reached, or names no embedder, changes
nothing: a store being down must not wipe what was learned about it. A snapshot
from before fingerprints, or a habit learned before its store first answered,
adopts the first name the store gives.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger("seren_corpus_callosum.learned")

SHAPE = 1              # bump when what a snapshot holds changes; another shape is ignored
SAVE_EVERY_S = 120.0   # how often the keeper asks the stores' embedders and looks for something to save
EMBEDDER_TIMEOUT_S = 3.0   # one quick GET per store; a slower store is "unknown" this time
STATE_FILE = "learned-state.json"   # the default snapshot, beside the config file


class Keeper:
    """Saves and restores a federation's habit and names tally, and keeps track
    of the embedder each store's habit was learned under. With no path nothing
    is written or read; the embedder check still runs."""

    def __init__(self, path: Optional[str]):
        self.path: Optional[Path] = Path(os.path.expanduser(path)) if path else None
        self.loaded_from_disk = False
        self.loaded_at: Optional[float] = None
        self.saved_at: Optional[float] = None
        self.error: Optional[str] = None
        self._saved_mark: Optional[tuple[int, int, int]] = None
        # store name -> the embedder its habit was learned under (kept whether
        # or not a snapshot is: the check runs either way), and when a change
        # last made it forget
        self.embedders: dict[str, str] = {}
        self.reset_at: dict[str, float] = {}
        self._embedder_changes = 0

    @property
    def enabled(self) -> bool:
        return self.path is not None

    # -- the snapshot ---------------------------------------------------

    def snapshot(self, federation, urls: dict[str, str]) -> dict[str, Any]:
        """What gets written: each store's recent best-hit distances (with the
        url and the embedder they were learned under) and the tally's rows."""
        return {
            "shape": SHAPE,
            "saved_at": time.time(),
            "fit": {name: {"url": urls.get(name), "embedder": self.embedders.get(name), "bests": bests}
                    for name, bests in federation.fit.bests().items()},
            "names": {"rows": federation.names.rows()},
        }

    def save(self, federation, urls: dict[str, str]) -> bool:
        """Write the snapshot now. False (and the reason kept in .error) if it
        could not be written; a failed save never raises."""
        if self.path is None:
            return False
        try:
            data = self.snapshot(federation, urls)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, self.path)
        except Exception as exc:  # noqa: BLE001 - a full disk must not take the service down
            self.error = f"save failed: {exc!r}"
            log.warning("learned state not saved to %s: %r", self.path, exc)
            return False
        self.saved_at, self.error = data["saved_at"], None
        self._saved_mark = self._mark(federation)
        return True

    def save_if_changed(self, federation, urls: dict[str, str]) -> bool:
        """Save only when something was learned since the last save."""
        if self.path is None or self._mark(federation) == self._saved_mark:
            return False
        return self.save(federation, urls)

    def load_into(self, federation, urls: dict[str, str]) -> bool:
        """Read the snapshot into `federation`'s habit and tally. False on a
        cold start; never raises."""
        if self.path is None or not self.path.is_file():
            return False
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("shape") != SHAPE:
                raise ValueError(f"shape {data.get('shape') if isinstance(data, dict) else type(data).__name__!r}, "
                                 f"this build reads shape {SHAPE}")
            fit = data.get("fit") or {}
            rows = (data.get("names") or {}).get("rows") or []
            if not isinstance(fit, dict) or not isinstance(rows, list):
                raise ValueError("fit or names is not the shape this build writes")
            habits, embedders = {}, {}
            for name, entry in fit.items():
                if not isinstance(entry, dict) or name not in urls or entry.get("url") != urls[name]:
                    continue                         # a store gone, or moved: it starts cold
                bests = [float(b) for b in entry.get("bests") or []]
                habits[name] = bests
                if entry.get("embedder"):            # a snapshot from before fingerprints has none
                    embedders[name] = str(entry["embedder"])
            tally = [[str(n) for n in row] for row in rows if isinstance(row, list)]
        except Exception as exc:  # noqa: BLE001 - a bad snapshot is a cold start, not a crash
            self.error = f"snapshot ignored: {exc!r}"
            log.warning("learned state in %s ignored: %r", self.path, exc)
            return False
        for name, bests in habits.items():
            federation.fit.seed(name, bests)
        federation.names.note(tally)
        self.embedders.update(embedders)
        self.loaded_from_disk, self.loaded_at, self.error = True, time.time(), None
        self._saved_mark = self._mark(federation)
        log.info("learned state loaded from %s: %d store habit(s), %d tally row(s)",
                 self.path, len(habits), len(tally))
        return True

    # -- the embedder fingerprint ---------------------------------------

    def check_embedders(self, federation, answered: dict[str, Optional[str]]) -> list[str]:
        """Compare what each store says it runs now with what its habit was
        learned under. `answered` holds only the stores that answered (name ->
        embedder, or None for a store that names none). A first name is
        adopted; a different name makes the store's habit forgotten. Returns
        the stores whose habit was forgotten."""
        forgot = []
        for name, now in answered.items():
            if not now:
                continue                             # names no embedder: says nothing either way
            was = self.embedders.get(name)
            if was == now:
                continue
            self.embedders[name] = now
            self._embedder_changes += 1
            if was is None:
                continue                             # the first name seen: adopted
            federation.fit.forget(name)
            self.reset_at[name] = time.time()
            forgot.append(name)
            log.warning("store %s changed embedder (%s -> %s): its habit is forgotten and learned again",
                        name, was, now)
        return forgot

    def report(self) -> dict[str, Any]:
        """For /stores: whether learned state is kept, how it stands, and each
        store's embedder and when its habit was last forgotten for a change."""
        stores = {n: {"embedder": self.embedders.get(n), "habit_reset_at": self.reset_at.get(n)}
                  for n in sorted(set(self.embedders) | set(self.reset_at))}
        return {"path": str(self.path) if self.path else None, "loaded_from_disk": self.loaded_from_disk,
                "loaded_at": self.loaded_at, "saved_at": self.saved_at, "error": self.error, "stores": stores}

    def _mark(self, federation) -> tuple[int, int, int]:
        """How much has been learned so far: unchanged means nothing new to save."""
        return federation.fit.changes, federation.names.changes, self._embedder_changes


async def ask_embedders(stores, transport, timeout: float = EMBEDDER_TIMEOUT_S) -> dict[str, Optional[str]]:
    """Which embedder each store says it runs (GET <url>/, through the same
    transport and bearer the fan uses). Only the stores that answered are in
    the result: name -> the embedder's name, or None when the store names none
    (an embedding-free store). A store that is down, slow or answers something
    else is left out, which the check reads as "unknown, change nothing"."""
    get = getattr(transport, "get_json", None)
    if get is None:
        return {}

    async def one(s):
        tok = s.resolve_token()
        try:
            body = await get(s.url.rstrip("/") + "/", headers={"Authorization": f"Bearer {tok}"} if tok else None,
                             timeout=timeout)
        except Exception:  # noqa: BLE001 - unknown this time, never fatal
            return None
        if not isinstance(body, dict):
            return None
        named = body.get("embedder") or body.get("embedding_model")
        return s.name, (str(named) if named else None)

    got = await asyncio.gather(*(one(s) for s in stores))
    return dict(g for g in got if g is not None)


def store_urls(config) -> dict[str, str]:
    """{store name: url} for the stores configured now (a CorpusCallosumConfig)."""
    return {s.name: s.url for s in config.federation.stores}


def default_state_path(config_file: Path) -> Optional[str]:
    """Where learned state is kept when state_path is not set: beside the
    config file, as the runtime overlay is. No config file, nothing kept."""
    return str(config_file.parent / STATE_FILE) if config_file.is_file() else None
