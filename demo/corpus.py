#!/usr/bin/env python3
"""Build the generated home folder the demo records: named files plus filler to 100,000."""

import argparse
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import test_labels as fixtures  # noqa: E402  # pyright: ignore[reportMissingImports]

TOTAL = 100_000
SITE = "6b1f2c4e-8a3d-4f5b-9c7e-2d4a6f8b0c1e"
CONFIDENTIAL = "3c5a9b7e-4d2f-4e1a-9b8c-2f6d1e0a7b54"

TEXT = {
    "Documents/Invoices/Invoice - March.pdf": "",
    "Downloads/Invoice - Laptop.pdf": "",
    "Work/Finance/Invoice - December.pdf": "",
    "Work/Proposals/Research proposal.md": "",
    "Work/Proposals/Website proposal.md": "",
    "Work/Notes/Design review notes.md": "",
    "Projects/blood-search/Code review checklist.md": "",
    "Documents/Quarterly report.docx": None,
}
ENCRYPTED = ["Work/HR/Salary review.xlsx", "Work/Deals/Acquisition plan.pptx"]
LABELED = ["Work/Legal/Contract review.docx"]
LABELED_ENCRYPTED = ["Work/Board/Board minutes.docx"]

WORDS = ("alpha atlas beacon cedar delta ember falcon garnet harbor indigo juniper kestrel "
         "lumen maple nimbus onyx pepper quartz raven sierra tango umber velvet willow").split()
PROJECT_FILES = ("src/{w}_{n}.py", "src/{w}/{n}.ts", "tests/test_{w}_{n}.py", "docs/{w}-{n}.md",
                 "assets/{w}_{n}.svg", "build/{w}_{n}.o")


def filler(rng):
    year = rng.choice(range(2018, 2026))
    kind = rng.random()
    if kind < .45:
        word = rng.choice(WORDS)
        pattern = rng.choice(PROJECT_FILES)
        return f"Projects/{word}-{rng.randrange(40)}/" + pattern.format(w=rng.choice(WORDS), n=rng.randrange(10**4))
    if kind < .70:
        return f"Pictures/{year}/{rng.choice(('IMG', 'DSC', 'PXL'))}_{rng.randrange(10**5):05d}.jpg"
    if kind < .85:
        return f"Music/{rng.choice(WORDS).title()} {rng.choice(WORDS).title()}/{rng.randrange(1, 20):02d} {rng.choice(WORDS).title()}.flac"
    return f"Archive/{year}/{rng.choice(WORDS)}/{rng.choice(WORDS)}-{rng.randrange(10**5)}.txt"


def build(home):
    named = len(TEXT) + len(ENCRYPTED) + len(LABELED) + len(LABELED_ENCRYPTED)
    for relative, content in TEXT.items():
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if content is None:
            fixtures.ooxml(path)
        else:
            path.write_text(content)
    label = fixtures.label_info((CONFIDENTIAL, SITE, 1, 0))
    for relative in ENCRYPTED + LABELED_ENCRYPTED:
        (home / relative).parent.mkdir(parents=True, exist_ok=True)
        fixtures.ole(home / relative, encrypted=True,
                     stream=label.encode() if relative in LABELED_ENCRYPTED else None)
    for relative in LABELED:
        (home / relative).parent.mkdir(parents=True, exist_ok=True)
        fixtures.ooxml(home / relative, label)
    rng = random.Random(6)
    made = set()
    while len(made) < TOTAL - named:
        relative = filler(rng)
        if relative in made:
            continue
        made.add(relative)
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    return TOTAL


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("home", type=Path)
    args = parser.parse_args()
    print(build(args.home))


if __name__ == "__main__":
    main()
