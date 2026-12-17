"""Checks one application bundle and lists its problems.

    python -m agent.check data/bundles/b001

A bundle is a folder: form.json (what the operator typed) plus one .txt per document.
"""
import json
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

from agent.extract import extract_fields
from agent.rules import check_bundle

SETTINGS = Path(__file__).resolve().parent.parent / "data" / "operator_settings.yaml"


def run(bundle_dir):
    bundle_dir = Path(bundle_dir)
    form = json.loads((bundle_dir / "form.json").read_text(encoding="utf-8"))
    docs = [{"file": f.name, **extract_fields(f.read_text(encoding="utf-8")).model_dump(mode="json")}
            for f in sorted(bundle_dir.glob("*.txt"))]
    settings = yaml.safe_load(SETTINGS.read_text(encoding="utf-8"))
    result = check_bundle(form["service"], form["applicant"], form["as_of"], docs, settings)
    return {"documents": docs, **result}


if __name__ == "__main__":
    load_dotenv()
    result = run(sys.argv[1])
    for d in result["documents"]:
        print(json.dumps(d, ensure_ascii=False))
    print(f"\nVerdict: {result['verdict']}")
    for i in result["issues"]:
        print(f"- [{i['severity']}] {i['code']} ({i['requirement']}): {i['message']}")
