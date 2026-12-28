# Rights by meaning (`OMNI_RIGHTS_BY_MEANING`)

The owner, 2026-12-28: "כן, תתקן את החסימה בחשבון שלי ותמשיך בכול הכוח". On his account "a game like Pokemon" is built with original characters and names.

## Why
`omni_prod/rights_ip.py` decides what a customer means by patterns and word lists. It stopped innocent requests, and in the release gate it did so after the build was paid for.
A longer list moves the mistake; it does not remove it. So a model reads the whole request once, before any money for the build, and code checks what it says.

## The road (`omni_prod/rights_meaning.py`)
1. **Read.** One reserved call of the conversation model for each distinct text: `{quote, names, spellings, kind, instead, ordinary_word}`. Code refuses the whole answer when a quote or
   a name is not in the request, a kind is unknown, or a place the old gate would stop on has no answer. A second call is made only when the first answer cannot be used.
2. **Decide**, before the quote, the approval and the reservation of a build, and before a change is admitted:

| kind | what happens |
|---|---|
| general, original, mention ("a WhatsApp button") | goes on as written |
| inspiration ("like Pokemon") | goes on; the name is replaced by a general description |
| own_asset ("my logo") | one confirmation, kept for the project and reused |
| exact_use, real_person, unclear | one card with every open item: "make something original" or "I have the right" |

3. **Build.** The worker takes the recorded decision from the row. Names that were not confirmed leave every text the builder's models read (request, contract, picture and video plans). Each
   version is cleaned of them, in words and file names, *before* its checks, so what passed is what is delivered.
4. **Release.** The gate uses the recorded decision and does not judge the text again. The result says in one line that original names and characters were made.

## When the reading fails
The old gate answers, *before* spending. Clear: the build goes on and the record says `floor`. Not clear: the same card, with "check again" when another try can help. Reason: this keeps today's
protection, adds no silent clearance and leaves no dead end. An answered card is not asked again for the same text.

## What a decision is bound to
The digest of the text, the project key and the account; the worker refuses a row whose record does not match. Answers are append only and hold the version and digest of the words shown, the language and
the time. A request cannot carry a decision: the item is made on the server. The confirmation is the customer's declaration (`verified: false`), not proof of a right.

## Flag and hosts
`off` (code default) | `owner` (`pricing.owner_account`) | `on`; any other value raises. Off, and every other account: the old gate as it was.
1. Deploy the worker (`infra/worker-host/write-env.sh` sets `owner`). Alone it changes nothing.
2. Then set `OMNI_RIGHTS_BY_MEANING=owner` on the API (Vercel). It makes the decisions.

With the API alone, a decision is asked for and the old gate still stops the build. To turn it off: the API first.

## Limits
- Cost: one call, estimated at $0.01 to $0.03 for each distinct text (about 5k tokens in, 0.7k out). An estimate: no live model was called.
- A model that calls a protected use "general" is believed when its quote is right. Code proves that every flagged place was answered, not that the answer is wise.
- A name that is also an ordinary word (Apple, Linear) is changed in the page's words only. Names inside a finished picture are not read.
- A build driven by an approved plan (`OMNI_PLAN_DRIVEN`) and a finished version that is only delivered cannot always be checked again; then it is delivered and the record says `left`.
- A continued build keeps the text its saved version was written from. The disclosure rules for synthetic people still run, and the checks of sexual content and of minors live elsewhere and are not touched.
