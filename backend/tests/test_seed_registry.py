"""The demo curator's institution must be a code the registry knows.

A curator scoped to an unknown code can verify nothing, and the admin page
would refuse to set it — the seed once named HAST, a collection acronym, and
the demo curator silently had no records in scope.
"""
import json
from pathlib import Path

from app.seed import DEMO_USERS

REGISTRY = Path(__file__).resolve().parents[2] / "data" / "registry.json"


def test_seeded_institutions_are_registry_codes():
    reg = json.loads(REGISTRY.read_text())
    codes = set(reg["institutions"]) | set(reg["aggregators"])
    for email, _, _, _, inst in DEMO_USERS:
        if inst:
            assert inst in codes, f"{email}: {inst} is not a registry.json code"
