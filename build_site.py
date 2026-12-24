#!/usr/bin/env python3
"""Builds the Stash plugin source: <out>/index.yml + one <plugin_id>.zip per plugin.

Each plugins/<id>/<id>.yml is a plugin. The zip holds the files the plugin needs at run time, taken from the committed
tree (tests/, test_*.py and screenshots stay out). index.yml version = "<yml version>-<last commit hash>", so Stash
offers an update after every change. Run: python3 build_site.py _site/main
"""
import datetime as dt
import hashlib
import io
import os
import subprocess
import sys
import zipfile

import yaml

OUT = sys.argv[1] if len(sys.argv) > 1 else "_site/main"
SKIP_PARTS = {"tests", "screenshots", "__pycache__", "samples"}


def git(*a):
    return subprocess.run(["git", *a], capture_output=True, text=True, check=True).stdout.strip()


def shipped(d):
    files = git("ls-files", "--", d).splitlines()
    out = []
    for f in files:
        rel = os.path.relpath(f, d)
        parts = rel.split("/")
        if SKIP_PARTS & set(parts[:-1]) or parts[-1].startswith("test_") or parts[-1] == "conftest.py" or parts[-1] == "README.md":
            continue
        out.append(f)
    return sorted(out)


def main():
    os.makedirs(OUT, exist_ok=True)
    index = []
    for pid in sorted(os.listdir("plugins")):
        d = os.path.join("plugins", pid)
        manifest = os.path.join(d, pid + ".yml")
        if not os.path.isfile(manifest):
            continue
        y = yaml.safe_load(open(manifest, encoding="utf-8"))
        files = shipped(d)
        commit = git("log", "-n", "1", "--pretty=format:%h", "--", *files)
        epoch = int(git("log", "-n", "1", "--pretty=format:%ct", "--", *files))
        stamp = dt.datetime.fromtimestamp(epoch, dt.timezone.utc)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files:
                info = zipfile.ZipInfo(os.path.relpath(f, d), date_time=stamp.timetuple()[:6])
                info.external_attr = 0o644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, open(f, "rb").read())
        data = buf.getvalue()
        open(os.path.join(OUT, pid + ".zip"), "wb").write(data)
        entry = {"id": pid, "name": y.get("name", pid),
                 "metadata": {"description": " ".join((y.get("description") or "").split())},
                 "version": f"{y.get('version', '0')}-{commit}",
                 "date": stamp.strftime("%Y-%m-%d %H:%M:%S"),
                 "path": pid + ".zip",
                 "sha256": hashlib.sha256(data).hexdigest()}
        if y.get("url"):
            entry["metadata"]["url"] = y["url"]
        index.append(entry)
        print(f"{pid}: {len(files)} files, {entry['version']}")
    with open(os.path.join(OUT, "index.yml"), "w", encoding="utf-8") as f:
        yaml.safe_dump(index, f, sort_keys=False, allow_unicode=True, width=1000)
    print(f"{len(index)} plugins -> {OUT}/index.yml")


if __name__ == "__main__":
    main()
