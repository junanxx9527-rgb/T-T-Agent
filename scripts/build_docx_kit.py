"""Package only tracked engine files and the public example for the DOCX kit."""
import hashlib
from pathlib import Path
import subprocess
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
out = root / "dist/tt-agent-docx-0.2.1.zip"
out.parent.mkdir(exist_ok=True)
names = ["quickstart.py", "requirements-docx.txt", "QUICKSTART.md",
         "examples/create_demo.py", "examples/rules/basic-thesis.json"]
names.extend(subprocess.check_output(
    ["git", "ls-files", "tt_agent/*.py"], cwd=root, text=True).splitlines())
with ZipFile(out, "w", compression=ZIP_DEFLATED) as archive:
    for name in sorted(names):
        archive.writestr(name, (root / name).read_bytes().replace(b"\r\n", b"\n"))
print(out.name, len(names), hashlib.sha256(out.read_bytes()).hexdigest())

