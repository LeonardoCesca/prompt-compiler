import argparse
import ast
import csv
import io
import json
import re
import warnings
from collections import Counter
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent


def _sha(value: bytes) -> str:
    return sha256(value).hexdigest()


def _notice(value: bytes) -> bytes:
    return value.replace(b"\r\n", b"\n").rstrip() + b"\n"


def records(name: str) -> list[dict]:
    return [json.loads(line) for line in (ROOT / f"{name}.jsonl").read_text(encoding="utf-8").splitlines() if line]


def _fetch(project, revision, path):
    url = f"https://raw.githubusercontent.com/{project}/{revision}/{quote(path)}"
    with urlopen(url, timeout=25) as response:
        return response.read()


def _literal(notebook, origin):
    cell = notebook["cells"][origin["cell"] - 1]
    if cell["cell_type"] != "code":
        raise ValueError("Notebook prompt origin must be a code cell.")
    # Inspect syntax only. Notebook code and prompts are never run.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        parsed = ast.parse("".join(cell["source"]))
    for node in parsed.body:
        if isinstance(node, ast.Assign) and node.lineno == origin["line"] and isinstance(node.value, ast.Constant):
            return node.value.value
    raise ValueError("Pinned notebook no longer contains the recorded literal.")


def verify_public(*, online=False):
    sources = json.loads((ROOT / "public-sources.json").read_text(encoding="utf-8"))
    prompts = records("public")
    if len(prompts) != 100 or len({row["sha256"] for row in prompts}) != 100:
        raise ValueError("The public evaluation requires 100 unique prompts.")
    hashes, licenses, origins, upstream = {}, {}, Counter(), {}
    for name, source in sources.items():
        if not re.fullmatch(r"[0-9a-f]{40}", source["revision"]) or source["license"] not in {"MIT-0", "CC0-1.0"}:
            raise ValueError(f"Invalid project revision or license for {name}.")
        license_bytes = _notice((ROOT / source["license_file"]).read_bytes())
        if _sha(license_bytes) != source["notice_sha256"]:
            raise ValueError(f"Local license notice differs from pinned source {name}.")
        if online:
            project, revision = source["repository"], source["revision"]
            original = _fetch(project, revision, source["license_path"])
            if _sha(original) != source["license_sha256"] or _notice(original) != license_bytes:
                raise ValueError(f"Upstream license notice differs for {name}.")
            for path, digest in source["files"].items():
                content = _fetch(project, revision, path)
                if _sha(content) != digest:
                    raise ValueError(f"Pinned upstream content differs for {path}.")
                upstream[name, path] = (
                    list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline="")))
                    if path.endswith(".csv") else json.loads(content)
                )
        licenses[name] = source["license"]
        hashes[name] = source["revision"]
    for case in prompts:
        origin = case["origin"]
        name, path = origin["source"], origin["file"]
        source = sources[name]
        if path not in source["files"] or not path.startswith(source.get("license_scope", "")):
            raise ValueError(f"Source file is outside the verified license scope: {case['id']}.")
        if _sha(case["prompt"].encode()) != case["sha256"] or not case["review"]:
            raise ValueError(f"Prompt text or review is incomplete: {case['id']}.")
        if online:
            artifact = upstream[name, path]
            if path.endswith(".csv"):
                item = artifact[origin["row"] - 1]
                expected = item["prompt"]
                if item["act"] != origin["title"]:
                    raise ValueError(f"CSV title differs for {case['id']}.")
            else:
                expected = _literal(artifact, origin)
            if expected != case["prompt"]:
                raise ValueError(f"Prompt differs from the pinned source: {case['id']}.")
        origins[name] += 1
    return {"prompts": len(prompts), "source_counts": dict(origins), "licenses": licenses,
            "revisions": hashes, "upstream_bytes_verified": online}


def main():
    parser = argparse.ArgumentParser(description="Verify pinned public prompts and license notices against GitHub.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    verified = json.dumps(verify_public(online=True), indent=2) + "\n"
    if args.output:
        args.output.write_text(verified, encoding="utf-8")
    print(verified, end="")


if __name__ == "__main__":
    main()
