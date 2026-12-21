"""Build only the public plugin files. Keep tests and local audits outside the ZIP."""
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

root = Path(__file__).resolve().parent
src = root / "citation-verifier"
skill = "skills/verify-citations/"
files = ["plugin.json", "LICENSE", "assets/monstera.svg", skill + "SKILL.md"]
files += [skill + "scripts/" + name + ".py"
          for name in ("model_review", "native_queue", "numeric_evidence", "verifier", "evidence_view")]
manifest = json.loads((src / "plugin.json").read_text())
settings = manifest["extensions"]["com.openai"]
assert settings["requires_local_executor"] is True
listing = settings["interface"]
for field, limit in (("displayName", 30), ("shortDescription", 30),
                     ("longDescription", 4000), ("developerName", 80)):
    assert 0 < len(listing[field]) <= limit
prompts = listing["defaultPrompt"]
assert 0 < len(prompts) <= 3 and len(set(prompts)) == len(prompts)
assert all(0 < len(p) <= 128 and "@" not in p for p in prompts)
for field in ("logo", "composerIcon"):
    icon = listing[field].removeprefix("./")
    assert icon in files
    svg = ElementTree.parse(src / icon).getroot()
    assert int(svg.get("width")) == int(svg.get("height")) >= 48
name = f"paper-trellis-verify-{manifest['version']}-desktop.zip"
with TemporaryDirectory() as work:
    folder = Path(work)
    archive = folder / name
    with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
        for path in files:
            data = (src / path).read_bytes()
            assert b"/Users/" not in data
            entry = ZipInfo(path)  # Fixed timestamp for repeatable archives.
            entry.external_attr = 0o100644 << 16
            bundle.writestr(entry, data, compress_type=ZIP_DEFLATED)
    with ZipFile(archive) as bundle:
        assert bundle.testzip() is None and bundle.namelist() == files
        bundle.extractall(folder)
    scripts = folder / skill / "scripts"
    check = [sys.executable, "-B"]
    shutil.copytree(root / "tests", folder / "tests")
    subprocess.run(check + ["-m", "unittest", "discover", "-s", "tests"],
                   cwd=folder, check=True)
    sample = folder / "sample.txt"
    sample.write_text("The example counted 42 entries [1].")
    result = folder / "out.txt"
    subprocess.run(check + [str(scripts / "verifier.py"), "extract", str(sample),
                            "--out", str(result)], check=True)
    assert sample.read_text() == result.read_text().strip()
    (root / name).write_bytes(archive.read_bytes())
    print(name, len(files), "files")
