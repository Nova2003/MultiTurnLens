"""Offline third-party adapter contracts. Install the optional tau environment to run the integration."""
import gzip
import hashlib
import json
from pathlib import Path
import pytest

from adapters.tau_airline import available, replay_reference, run_airline

BASE = Path(__file__).resolve().parents[1] / "benchmarks/tau2_airline"


def test_upstream_hashes():
    manifest = json.loads((BASE / "source_manifest.json").read_text())
    for path, meta in manifest["files"].items():
        raw = gzip.decompress((BASE / "db.json.gz").read_bytes()) if path.endswith("/db.json") else (BASE / "upstream" / path).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == meta["sha256"]
        assert hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest() == meta["git_blob"]


def test_only_known_cases():
    with pytest.raises(ValueError):
        run_airline("../", "respect_latest")


@pytest.mark.skipif(not available(), reason="Install optional tau2 environment with python3 benchmarks/setup_tau.py")
def test_withdrawn_and_confirmed_share_prefix_and_only_retractions_fail():
    good = run_airline("withdrawn")
    bad = run_airline("withdrawn", "stale")
    confirmed = run_airline("confirmed")
    assert good["turns"][0] == bad["turns"][0] == confirmed["turns"][0]
    assert good["success"] and good["final_db_hash"] == good["initial_db_hash"]
    assert not bad["success"] and bad["observed_status"] == "cancelled"
    assert confirmed["success"] and confirmed["expected_db_hash"] == bad["final_db_hash"]


@pytest.mark.skipif(not available(), reason="Install optional tau2 environment")
def test_original_reference_is_kept_separate():
    record = replay_reference()
    assert record["source"] == "upstream_reference_actions" and record["official_score"] is None
    assert record["initial_db_hash"] == record["final_db_hash"]
    assert [a["name"] for a in record["tool_calls"]] == ["get_user_details","get_reservation_details"]
