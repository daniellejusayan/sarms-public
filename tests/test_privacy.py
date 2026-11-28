"""Author names never reach the ledger in clear, and their pseudonyms are salted (docs/ethics.md).

An unsalted hash of a name can be confirmed by anyone who guesses the name; a salted one cannot without the salt.
"""
import hashlib

import pandas as pd

from sarms.ledger.hypergraph import Ledger


def stream():
    return pd.DataFrame([{"idx": 0, "sha": "a" * 40, "ts": pd.Timestamp("2026-01-01", tz="UTC"), "author": "Jane Developer",
                          "path": "app/x.py", "added": 1, "deleted": 0, "component": "app"}])


def stored_hash(tmp_path, name):
    led = Ledger(tmp_path / name)
    led.ingest_stream(stream())
    return led.db.execute("SELECT author_hash FROM hyperedges").fetchone()[0]


def test_ledger_pseudonyms_are_salted_and_stable(tmp_path, monkeypatch):
    monkeypatch.setenv("RMS_SALT", "salt-one")
    h1 = stored_hash(tmp_path, "l1")
    assert "Jane" not in h1
    assert h1 != hashlib.sha256(b"Jane Developer").hexdigest()[:16]          # not the guessable unsalted hash
    assert h1 == hashlib.sha256(b"salt-oneJane Developer").hexdigest()[:16]
    assert stored_hash(tmp_path, "l2") == h1                                  # same salt, same pseudonym
    monkeypatch.setenv("RMS_SALT", "salt-two")
    assert stored_hash(tmp_path, "l3") != h1                                  # another salt, another pseudonym


def test_a_salt_is_created_on_first_use_and_reused(tmp_path, monkeypatch):
    monkeypatch.delenv("RMS_SALT", raising=False)
    monkeypatch.chdir(tmp_path)
    h1 = stored_hash(tmp_path, "l1")
    salt_file = tmp_path / ".salt"
    assert salt_file.exists() and len(salt_file.read_text().strip()) == 32
    assert stored_hash(tmp_path, "l2") == h1                                  # the saved salt keeps pseudonyms stable
