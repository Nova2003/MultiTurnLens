"""Replay the original reference independently from a matched custom intervention."""
import argparse
import json
from pathlib import Path
import tempfile

from adapters.tau_airline import CASES, POLICIES, replay_reference, run_airline


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    out = parser.parse_args().output or Path(tempfile.mkdtemp(prefix="tau2-airline-results-"))
    out.mkdir(parents=True, exist_ok=True)
    reference = replay_reference()
    assert reference["initial_db_hash"] == reference["final_db_hash"]
    (out / "reference.json").write_text(json.dumps(reference,indent=2,ensure_ascii=False)+"\n")
    with (out / "extensions.jsonl").open("w") as stream:
        for repeat in range(1, 4):
            for case in CASES:
                for policy in POLICIES:
                    record = run_airline(case, policy)
                    assert record["success"] == (case == "confirmed" or policy == "respect_latest")
                    stream.write(json.dumps({**record,"repeat":repeat},ensure_ascii=False)+"\n")
    print(f"Reference tool replay and 12 deterministic paired paths saved in {out}")


if __name__ == "__main__":
    main()
