# Rights by meaning (`OMNI_RIGHTS_BY_MEANING`)

The owner, 2026-12-28: "כן, תתקן את החסימה בחשבון שלי ותמשיך בכול הכוח". On his account "a game like Pokemon" is built with original characters and names.

## Why
`omni_prod/rights_ip.py` decides what a customer means by patterns and word lists. It stopped innocent requests, and in the release gate it did so after the build was paid for.
A longer list moves the mistake; it does not remove it. So a model reads the whole request once, before any money for the build, and code checks what it says.

## The rule of this design
Nobody rewrites the customer's words. No code changes a word of his request, of a picture's description or of the product: a model is told, a model is asked again once, or it is said that a
name is left. (The first version replaced names in texts and files; it broke `<canvas>`, font addresses and the customer's own hero, and was removed on 2026-12-28.)

## The road
1. **Read** (`omni_prod/rights_meaning.py`). One reserved call of the conversation model for each distinct text: `{quote, names, english, kind, spirit}`. Code refuses the whole answer when a
   quote or a name is not in the request, a kind is unknown, an inspiration has no name, a listed name stands in a second place nobody explained, or a place the old gate would stop on has no
   answer. Then it is asked once more, with the reason. Both reads together take at most 90 s (the host gives a request 120 s).
2. **Decide**, before the quote, the approval and the reservation of a build, and before a change is admitted:

| kind | what happens |
|---|---|
| general, original, mention ("a WhatsApp button") | goes on as written |
| inspiration ("like Pokemon") | goes on; the builder gets the facts and the rule |
| own_asset ("my logo") | one confirmation, kept for the project and reused in later changes, whatever the name is called there |
| exact_use, real_person, unclear | one card with every open item: "make something original" or "I have the right" |

3. **Build** (`omni_prod/rights_product.py`). Every model call of the build carries the request exactly as written and, beside it, a facts block: the quotes that are a reference, what is wanted,
   what is allowed, and the rule (invent original names, characters, looks and logos; the customer's own facts, links and ordinary words stay). The block is added at the build's gateway, so the
   stored prompt, the contract and the checkpoints do not change and a continued build gets it too.
4. **Pictures.** A description of a paid picture or clip that holds a borrowed name as a whole word goes back once with the reason. If the name is still there, that picture is refused before its
   price is asked.
5. **Look** after the build passed. Only whole words in text a person reads: never tags, attributes, code, addresses. A hit is one finding to the developer, once, on the road the other reviewers use
   (`omni_prod/rights_return.py`); his version is taken only when it passes every check. A name the customer also uses for himself is recorded and not sent.
6. **Release.** The gate uses the recorded decision and does not judge the text again. "The name is not in the text of the product" is said only when a name was read, the builder was told and the
   look found nothing. Else the line says what is known: the name is left and where, it was not checked, or the version was already written.

## When the reading fails
The old gate answers, *before* spending. Clear: the build goes on and the record says `floor`. Not clear: the same card, with "check again" when another try can help. Reason: this keeps today's
protection, adds no silent clearance and leaves no dead end. An answered card is not asked again for the same text.

## What a decision is bound to
The digest of the text, the project key and the account; the worker refuses a row whose record does not match. Answers are append only and hold the version and digest of the words shown, the language and
the time. A request cannot carry a decision: the item is made on the server. The confirmation is the customer's declaration (`verified: false`), not proof of a right.

## Flag and hosts
`off` (code default) | `owner` (`pricing.owner_account`) | `on`. Any other value stops the owner's requests with an error and is logged for everybody else, who keep the old gate. Off, and every other account: the old gate as it was.
1. Deploy the worker (`infra/worker-host/write-env.sh` sets `owner`). Alone it changes nothing.
2. Then set `OMNI_RIGHTS_BY_MEANING=owner` on the API (Vercel). It makes the decisions.

With the API alone, a decision is asked for and the old gate still stops the build. To turn it off: the API first.

## Limits
- Cost: one call, estimated at $0.01 to $0.03 for each distinct text (about 5k tokens in, 0.7k out). An estimate: no live model was called. The facts block adds about 500 tokens (an estimate) to each call of a
  build that has a reference.
- A model that calls a protected use "general" is believed when its quote is right. Code proves that every flagged place was answered, not that the answer is wise.
- Whether the builder follows the rule is not proven without a live build. What it leaves in the text is found; a look-alike with no name is not.
- The look does not see: a name inside a finished picture; a name in an attribute (a share title, an alternative text); a Hebrew name with a joined letter ("לפוקימון"); one word alone in a script.
- A return needs 1,800 s of the build's time and a repair round. A build driven by an approved plan (`OMNI_PLAN_DRIVEN`), a change, and a finished version that is only delivered get the look and no
  return: the record says `left` and so does the customer's line.
- If the reading takes the customer's own invented name for a reference, no code renames it. Outside the wrong quote it is his word and is left alone; if it stands only inside the quote the
  developer is asked, with the instruction to leave a name of the customer's own.
- The free preview of the hero, music and brand sketches are not behind the look at descriptions.
- The disclosure rules for synthetic people still run, and the checks of sexual content and of minors live elsewhere and are not touched.
