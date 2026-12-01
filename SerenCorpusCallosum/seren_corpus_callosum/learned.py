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

With `state_path` set, both are written to one small JSON snapshot:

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
cold. A store whose embedder changes keeps its url, so to forget its habit, stop
the service and delete the snapshot (or leave `state_path` blank, the default,
and nothing is kept).
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger("seren_corpus_callosum.learned")

SHAPE = 1              # bump when what a snapshot holds changes; another shape is ignored
SAVE_EVERY_S = 120.0   # how often the keeper looks for something new to save


class Keeper:
    """Saves and restores a federation's habit and names tally. With no path it
    does nothing at all, so an install that never sets one writes nothing."""

    def __init__(self, path: Optional[str]):
        self.path: Optional[Path] = Path(os.path.expanduser(path)) if path else None
        self.loaded_from_disk = False
        self.loaded_at: Optional[float] = None
        self.saved_at: Optional[float] = None
        self.error: Optional[str] = None
        self._saved_mark: Optional[tuple[int, int]] = None

    @property
    def enabled(self) -> bool:
        return self.path is not None

    # -- the snapshot ---------------------------------------------------

    @staticmethod
    def snapshot(federation, urls: dict[str, str]) -> dict[str, Any]:
        """What gets written: each store's recent best-hit distances (with the
        url they were learned from) and the tally's rows."""
        return {
            "shape": SHAPE,
            "saved_at": time.time(),
            "fit": {name: {"url": urls.get(name), "bests": bests}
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
        self._saved_mark = _mark(federation)
        return True

    def save_if_changed(self, federation, urls: dict[str, str]) -> bool:
        """Save only when something was learned since the last save."""
        if self.path is None or _mark(federation) == self._saved_mark:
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
            habits = {}
            for name, entry in fit.items():
                if not isinstance(entry, dict) or name not in urls or entry.get("url") != urls[name]:
                    continue                         # a store gone, or moved: it starts cold
                bests = [float(b) for b in entry.get("bests") or []]
                habits[name] = bests
            tally = [[str(n) for n in row] for row in rows if isinstance(row, list)]
        except Exception as exc:  # noqa: BLE001 - a bad snapshot is a cold start, not a crash
            self.error = f"snapshot ignored: {exc!r}"
            log.warning("learned state in %s ignored: %r", self.path, exc)
            return False
        for name, bests in habits.items():
            federation.fit.seed(name, bests)
        federation.names.note(tally)
        self.loaded_from_disk, self.loaded_at, self.error = True, time.time(), None
        self._saved_mark = _mark(federation)
        log.info("learned state loaded from %s: %d store habit(s), %d tally row(s)",
                 self.path, len(habits), len(tally))
        return True

    def report(self) -> dict[str, Any]:
        """For /stores: whether learned state is kept, and how it stands."""
        return {"path": str(self.path) if self.path else None, "loaded_from_disk": self.loaded_from_disk,
                "loaded_at": self.loaded_at, "saved_at": self.saved_at, "error": self.error}


def _mark(federation) -> tuple[int, int]:
    """How much has been learned so far: unchanged means nothing new to save."""
    return federation.fit.changes, federation.names.changes


def store_urls(config) -> dict[str, str]:
    """{store name: url} for the stores configured now (a CorpusCallosumConfig)."""
    return {s.name: s.url for s in config.federation.stores}
