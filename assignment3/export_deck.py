"""Copy a passed run to final/ and export its deck to PDF with LibreOffice. No model is used.

    python export_deck.py <run_id>
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from outline_schema import WORKSPACE

FINAL = Path(__file__).resolve().parent / "final"


def find_soffice():
    mac = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    found = shutil.which("soffice") or shutil.which("libreoffice") or (mac if Path(mac).is_file() else None)
    if not found:
        raise RuntimeError("LibreOffice was not found. It is needed only for the PDF export.")
    return found


def to_pdf(deck, folder):
    """Export without editing. The PDF has the same name as the deck."""
    deck, pdf = Path(deck).resolve(), Path(folder).resolve() / f"{Path(deck).stem}.pdf"
    with tempfile.TemporaryDirectory() as profile:  # A private profile also works while LibreOffice is open.
        subprocess.run([find_soffice(), f"-env:UserInstallation={Path(profile).as_uri()}", "--headless",
                        "--convert-to", "pdf", "--outdir", str(pdf.parent), str(deck)],
                       check=True, capture_output=True, timeout=180)
    if not pdf.is_file():  # LibreOffice can exit with 0 without writing a file.
        raise RuntimeError(f"LibreOffice did not create {pdf.name}")
    return pdf


def publish(run_id, workspace=WORKSPACE, final=FINAL):
    """Replace final/ with the files of one run. Only a run that passed every check is accepted."""
    run_dir = Path(workspace) / "runs" / run_id
    report = json.loads((run_dir / "report.json").read_text("utf-8"))
    if report["status"] != "passed":
        raise ValueError(f"run {run_id} has status {report['status']!r} and cannot be published")
    deck = Path(workspace) / report["deck"].lstrip("/")
    final = Path(final)
    final.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:  # Export first, so a failure leaves final/ as it was.
        staged = Path(folder)
        shutil.copy(deck, staged / "four_levels.pptx")
        to_pdf(staged / "four_levels.pptx", staged)
        shutil.copy(deck.with_suffix(".spec.json"), staged / "outline.json")
        shutil.copy(run_dir / "report.json", staged / "report.json")
        shutil.copy(run_dir / "trace.jsonl", staged / "trace.jsonl")
        for file in staged.iterdir():
            shutil.copy(file, final / file.name)
    return sorted(file.name for file in final.iterdir())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python export_deck.py <run_id>")
    print("\n".join(publish(sys.argv[1])))
