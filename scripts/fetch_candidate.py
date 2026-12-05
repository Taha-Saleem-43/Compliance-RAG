"""Download the five public candidate documents and record their exact revisions."""
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1] / "data" / "candidate"
NAMES = ["Domestic-Air-Travel-Policy-Wording", "Home-Insurance-Policy-Wording",
         "Motor-Insurance-Policy-Wording", "Personal-Accident-Insurance-Policy-Wording",
         "Policy-Wording-ScheduleEx.-Countries"]

if __name__ == "__main__":
    ROOT.mkdir(parents=True, exist_ok=True)
    manifest = ROOT / "manifest.json"
    pinned = {row["file"]:row["sha256"] for row in json.loads(manifest.read_text())} if manifest.exists() else {}
    records = []
    for name in NAMES:
        filename = name + ".pdf"
        url = "https://ublinsurers.com/media/policy-wordings/" + filename
        path = ROOT / filename
        if path.exists():
            content = path.read_bytes()
        else:
            with urlopen(Request(url, headers={"User-Agent": "InsuranceQA/1.0"}), timeout=90) as response:
                content = response.read()
        checksum = hashlib.sha256(content).hexdigest()
        if not content.startswith(b"%PDF") or (pinned and pinned.get(filename) != checksum):
            raise ValueError(f"Unexpected document revision: {filename}")
        if not path.exists():
            path.write_bytes(content)
        records.append(dict(file=filename, url=url, sha256=checksum))
    if not pinned:
        manifest.write_text(json.dumps(records, indent=2))

