"""Publish to a real address (warehouse item 131; spec docs/spec/publish-to-a-real-address.md, slice 1, tier A).

The approved version's files are frozen into a SNAPSHOT (each file by the hash of its bytes, listed in a manifest), the
snapshot is stored under those hashes, and a public address serves exactly those bytes: generated code never runs on our server
for a visitor (the page's own scripts run in the visitor's browser, as on any site). One pointer per site says which release the address shows; publishing and unpublishing are one conditional
switch of that pointer. Nothing here is on by default: OMNI_SITE_PUBLISH must be on and the sites domain and the object
store must be configured, otherwise every route refuses loudly (config.SitesNotConfigured).

Modules: names (the address rules), snapshot (files -> manifest, eligibility), words (the customer's sentences, Hebrew, English
and Arabic), store (the four tables of migration 051), service (publish / unpublish), serve (what the public address answers),
live (the check that reads the address back from outside), config (the flag, the sites domain rules and what must be set),
takedown (a deleted project's or account's site goes offline in the lifecycle's own transaction)."""
