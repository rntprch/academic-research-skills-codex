#!/usr/bin/env python3
"""Synchronize only this fork's profile and root router to the materialized plugin."""
import argparse
from pathlib import Path
import shutil


def sync(check=False):
    suite = Path(__file__).resolve().parents[2]
    repository = suite.parents[1]
    target = repository/'plugins/ars-codex/skills/academic-research-suite'
    if not target.is_dir():
        raise ValueError('Run the synchronizer from the source checkout, not an installed plugin')
    files = [suite/'SKILL.md', Path(__file__).resolve()]
    files += [p for p in (suite/'codex/causal_bk').rglob('*')
              if p.is_file() and p.suffix in ('.md','.py','.json') and '__pycache__' not in p.parts]
    mismatches = []
    for source in files:
        destination = target/source.relative_to(suite)
        if not destination.is_file() or source.read_bytes() != destination.read_bytes():
            mismatches.append(str(source.relative_to(suite)))
            if not check:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
    if check and mismatches:
        raise ValueError('Plugin mirror differs: '+', '.join(mismatches))
    return len(files)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    try:
        print(f'{sync(args.check)} profile/router files checked')
    except ValueError as exc:
        parser.exit(1, str(exc)+'\n')
