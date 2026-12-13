import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_generated_docs_are_current():
    r = subprocess.run([sys.executable, "scripts/gen_docs.py", "--check"], cwd=ROOT / "api", capture_output=True,
                       text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_sample_datasets_upload_cleanly(client):
    for name, mime in (("yardstick-core.json", "application/json"), ("sample-upload.csv", "text/csv")):
        data = (ROOT / "datasets" / name).read_bytes()
        r = client.post("/api/datasets/upload", data={"name": f"Sample {name}"}, files={"file": (name, data, mime)})
        assert r.status_code == 200, (name, r.text)
    sets = {d["name"]: d for d in client.get("/api/datasets").json()}
    assert sets["Sample yardstick-core.json"]["tasks"] == 30
    assert sets["Sample sample-upload.csv"]["tasks"] == 3
