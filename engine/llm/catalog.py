"""Curated model metadata plus local installation checks."""

import json
import os

from .hub import local_repo_path

CATALOG_PATH = os.path.join(os.path.dirname(__file__), 'catalog.json')


def models():
    with open(CATALOG_PATH, encoding='utf-8') as f:
        return json.load(f)['models']


def installed(entry):
    root = local_repo_path(entry['repo_id'])
    if not os.path.isdir(root):
        return False
    files = entry.get('files', [])
    return all(os.path.isfile(os.path.join(root, name)) for name in files)


def fit(entry, model_budget_gb):
    return float(entry.get('estimated_ram_gb', 0)) <= float(model_budget_gb)

