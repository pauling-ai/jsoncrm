"""Configuration loader for jsoncrm.

Supports `.crm.json` in the working directory or an explicit ``--config`` path.
Falls back to built-in marketing-CRM defaults when no config is found.
"""

import json
from pathlib import Path

from jsoncrm.schema import JSON_DB_ENCODING

DEFAULT_MARKETING_CONFIG = {
    "name": "marketing-crm",
    "pipeline": {
        "stages": [
            {"name": "leads", "file": "leads.json"},
            {"name": "prospects", "file": "prospects.json"},
            {"name": "customers", "file": "customers.json"},
        ],
        "transitions": {
            "leads": ["prospects"],
            "prospects": ["customers"],
        },
    },
    "identity": {
        "primary": "linkedin_url",
        "fallback": ["id"],
    },
    "scores": {
        "order": ["⭐", "⭐⭐", "⭐⭐⭐", "⭐⭐⭐⭐", "⭐⭐⭐⭐⭐"],
        "disqualified": "❌",
    },
    "blocklist": {
        "file": "competitors.json",
        "match_fields": ["company", "name"],
    },
}


def _deep_merge(base, override):
    """Recursively merge *override* into *base*."""
    result = {}
    for key, value in base.items():
        if key in override:
            if isinstance(value, dict) and isinstance(override[key], dict):
                result[key] = _deep_merge(value, override[key])
            else:
                result[key] = override[key]
        else:
            result[key] = value
    # Add keys that exist only in override
    for key, value in override.items():
        if key not in base:
            result[key] = value
    return result


def _resolved_config(override):
    """Apply *override* on top of the built-in defaults.

    Anything the config leaves out keeps its default, with two exceptions: a
    custom CRM must not inherit the marketing pipeline's transitions or its
    ``id`` identity fallback. ``pipeline.transitions`` is used as written rather
    than merged with the defaults, and a config that sets ``identity`` gets only
    the fallback fields it names.
    """
    config = _deep_merge(DEFAULT_MARKETING_CONFIG, override)
    if isinstance(override.get("identity"), dict):
        config["identity"]["fallback"] = override["identity"].get("fallback") or []
    pipeline = override.get("pipeline")
    if isinstance(pipeline, dict) and "transitions" in pipeline:
        config["pipeline"]["transitions"] = pipeline["transitions"]
    return config


class Config:
    """Domain-agnostic CRM configuration."""

    def __init__(self, data):
        self._data = data

    @classmethod
    def from_file(cls, path=None):
        """Load config from *path* or fall back to ``.crm.json`` in cwd."""
        if path is not None:
            config_path = Path(path)
        else:
            config_path = Path(".crm.json")

        if config_path.exists():
            with open(config_path, encoding=JSON_DB_ENCODING) as f:
                override = json.load(f)
            return cls(_resolved_config(override))
        return cls(_deep_merge(DEFAULT_MARKETING_CONFIG, {}))

    # --- pipeline ---

    @property
    def pipeline_stages(self):
        return self._data["pipeline"]["stages"]

    @property
    def pipeline_transitions(self):
        return self._data["pipeline"].get("transitions", {})

    @property
    def pipeline_transition_maps(self):
        return self._data["pipeline"].get("maps", {})

    def transition_map(self, source, destination):
        return self.pipeline_transition_maps.get(f"{source}->{destination}")

    @staticmethod
    def stage_recent_key(stage):
        return stage.get("recent_key", "added")

    # --- identity ---

    @property
    def identity_primary(self):
        return self._data["identity"]["primary"]

    @property
    def identity_fallback(self):
        return self._data["identity"].get("fallback", [])

    # --- scores ---

    def _scores_block(self):
        # A missing, null, or explicitly empty "scores" block all mean the
        # same thing: no override was really provided, so fall back to the
        # default rather than silently producing zero valid scores or
        # crashing on None.
        return self._data.get("scores") or DEFAULT_MARKETING_CONFIG["scores"]

    @property
    def score_order(self):
        order = self._scores_block().get("order") or DEFAULT_MARKETING_CONFIG["scores"]["order"]
        return {s: i + 1 for i, s in enumerate(order)}

    @property
    def score_order_descending(self):
        order = self._scores_block().get("order") or DEFAULT_MARKETING_CONFIG["scores"]["order"]
        return list(reversed(order))

    @property
    def disqualified_score(self):
        return self._scores_block().get("disqualified") or DEFAULT_MARKETING_CONFIG["scores"]["disqualified"]

    # --- blocklist ---

    @property
    def blocklist_file(self):
        return self._data["blocklist"]["file"]

    @property
    def blocklist_match_fields(self):
        return self._data["blocklist"].get("match_fields", ["company", "name"])
