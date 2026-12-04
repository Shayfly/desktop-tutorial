"""The usage ledger of the logo sketches, as a log (the owner, 2026-12-01: "לא צריך לאשר רק לחשב עלויות כרגע").

provider_usage_events cannot take a sketch: it has a foreign key to a build's capability requirement (infra/postgres/017) and a
sketch is paid before any build exists. A schema change is the owner's decision, and he decided for now only to COUNT the cost.
So a sketch's spend is recorded twice, with no table and no migration:

  1. one structured INFO line per paid call (`logo_sketch_spend {...}`), the same fields the usage ledger would have held, and
  2. the same event in the project's own brief (brief.assets['brand_logo'].spend_events, newest 60), which the build reads.

It has the interface of CapabilityRepository.record_usage_event, which SketchSession and the vector fallback call.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from decimal import Decimal

LOG = logging.getLogger(__name__)
KEEP = 60


def _plain(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


class LogLedger:
    """One per request. `events` are what this request spent; `attach` writes them into the brief's logo record."""

    def __init__(self):
        self.events: list[dict] = []
        self._keys: set[str] = set()

    def record_usage_event(self, *, event_key: str, build_id: str, requirement_id: str, provider: str, pricing_version: str,
                           estimated_cost_usd, maximum_cost_usd, actual_cost_usd, usage, evidence=None) -> bool:
        """True when the event is new, False for a repeated event_key (as the table's ON CONFLICT DO NOTHING says)."""
        if event_key in self._keys:
            return False
        self._keys.add(event_key)
        event = _plain({'event_key': event_key, 'build_id': build_id, 'requirement_id': requirement_id, 'provider': provider,
                        'pricing_version': pricing_version, 'estimated_cost_usd': estimated_cost_usd,
                        'maximum_cost_usd': maximum_cost_usd, 'actual_cost_usd': actual_cost_usd, 'usage': dict(usage or {}),
                        'evidence': dict(evidence or {}),
                        'at': datetime.now(timezone.utc).isoformat(timespec='seconds')})
        self.events.append(event)
        LOG.info('logo_sketch_spend %s', json.dumps(event, sort_keys=True, ensure_ascii=False, default=str))
        return True

    def attach(self, brief, key: str) -> int:
        """Append this request's events to the brief's logo record (when there is one). Returns how many were written."""
        rec = brief.assets.get(key)
        if not self.events or not isinstance(rec, dict):
            return 0
        rec['spend_events'] = (list(rec.get('spend_events') or []) + self.events)[-KEEP:]
        return len(self.events)
