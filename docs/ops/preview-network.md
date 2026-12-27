# Network isolation of running previews (E07 stage 1)

Flag `OMNI_PREVIEW_NETWORK_ISOLATION=off|on` on the worker host. Default **off**; any other value stops the preview with
an error. Code: `omni_prod/preview_network.py`. (Not to be confused with [preview-isolation.md](preview-isolation.md),
which is about the database of a Vercel preview.)

| A preview tries to reach | off (today) | on |
|---|---|---|
| another preview | open | blocked |
| a service on the host by a local address, other Docker networks, private addresses | open to Docker's bridge; the host's own firewall decides the rest | blocked |
| cloud metadata (`169.254.169.254`) | same | blocked, except DNS (port 53), which Oracle serves on that address |
| the public internet | open | open: closing it is the owner's decision |
| answers to the router and the health probe | open | open |

On also means: no swap beyond the 512 MB, and at most 20 MB of container log.

- **Turn on:** `OMNI_PREVIEW_NETWORK_ISOLATION=on` in `WORKER_ENV_OVERRIDES`, then deploy the worker. The deploy step
  "Prove previews are isolated from each other and from the host" runs before the old workers stop. It must print `PASS`;
  otherwise the deploy ends there and the old workers keep serving.
  One exception, once the flag is already on: the build has moved the tag `omni-preview-worker:latest`, which also names
  the image that writes the rules. If that new image is what is broken, the old worker starts no new preview until the tag
  is put back on the image it runs:
  `docker tag "$(docker inspect -f '{{.Image}}' omni-worker-preview-worker-1)" omni-preview-worker:latest`.
- **Previews that already run** keep the old network until they are stopped or expire.
- **Turn off:** set `off` and deploy. The network and the rules stay on the host and touch nothing: they match only the
  interface `omni-prv0`.
- **A preview does not start and says "preview firewall was not applied":** the guard container could not write the rules.
  This is the intended result: with the flag on, a preview that cannot be protected is not started.
- **After a firewall reload on the host**, previews that already run are open until the next preview starts; that start
  puts the rules back for all of them.
- **A rollback** to an image from before this change ignores the flag.
- **`OMNI_PREVIEW_GUARD_IMAGE`** names the image that writes the rules (default `omni-preview-worker:latest`).
- **Container names:** a preview's container no longer carries its id. Find it with
  `docker ps --filter label=omni.preview_id=prv_...`.
- **Not covered here:** a size limit on a product's `/data` (E07 stage 5), IPv6 (the network has none), and the server's
  public address, which a preview reaches like any visitor from the internet.
- **Not checked by anything:** that name resolution (DNS) works inside a preview on the server. Try one product that calls
  the internet right after turning the flag on.
