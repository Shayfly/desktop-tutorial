"""The product's own administrator door (the owner, 2026-12-28: a button "כניסה כמנהל האתר", on his account only for now).

OMNI_OWNER_ACCESS = off | owner | on, default off (`owner`: the owner's account only, pricing.owner_account through
feature_flags.owner_or_all); any other value raises. This package holds the flag and the one question the platform asks of
a version. The product module is owner_access.py beside this file (docs/design/owner-access.md), placed in the product byte
for byte; its placement in a build is a separate package of work and extends this file.
"""
from __future__ import annotations

FLAG = 'OMNI_OWNER_ACCESS'
FILE = 'owner_access.py'


def enabled(account_id=None) -> bool:
    from ..feature_flags import owner_or_all
    return owner_or_all(FLAG, account_id)


def held(files) -> bool:
    """Does this version contain owner_access.py (at the root of the product, where the product imports it)?"""
    return FILE in (files or {})
