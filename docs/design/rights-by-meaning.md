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
| own_asset ("my logo") | one press per project: several own things are one item on the card, and "it is mine" is reused for every later own thing of the project. His own names are never treated as borrowed, also when he asks for a new design |
| exact_use, real_person, unclear | one card with every open item: "make something original" or "I have the right" |

3. **Build** (`omni_prod/rights_product.py`). Every model call of the build carries the request exactly as written and, beside it, a facts block: the quotes that are a reference, what is wanted,
   what is allowed, and the rule (invent original names, characters, looks and logos; the customer's own facts, links and ordinary words stay). The block is added at the build's gateway, so the
   stored prompt, the contract and the checkpoints do not change and a continued build gets it too.
4. **Pictures.** A description of a paid picture or clip that holds a borrowed name as a whole word goes back once with the reason. The English line that opens every picture of a
   game goes back once for all of them. This step never stops a build: when the call or the storage fails, or the new description still has the name, the picture is bought from the
   description as it was, the record holds why, and the customer's line says that a picture's description still held the name. Only a rewrite without the name is stored, so a later
   try asks again.
5. **Look** after the build passed. Only whole words in text a person reads: never tags, attributes, code, addresses. A hit is one finding to the developer, once, on the road the other reviewers use
   (`omni_prod/rights_return.py`); his version is taken only when it passes every check. A name the customer also uses for himself is recorded and not sent. The version he returns must also name it fewer times, or the passed version stays.
   Detection only (said as "may appear", never sent back and never changed): the name after one or two joined Hebrew letters, and a script string that is exactly the name.
6. **Release.** The gate uses the recorded decision and does not judge the text again. The line says only what was done: the name was looked for as a separate word and not found, and
   joined letters and titles drawn by code are not fully checked. Else it says that the name is left or may appear and where, that it was not checked, or that the version was
   already written.

## When the reading fails
Nothing is asked and nothing stops. What the old gate would stop on (a pattern, which cannot tell a knight from a real person or goods on sale from a copy) is given to the builder as
*possibly* somebody else's, with the rule: make an original where it does, keep it where it is the customer's own, goods he sells or a service he uses. The record says `floor`, the
names are only reported ("may appear"), and the customer is told that the request was not read. A later admission of the same text reads again.

## What a decision is bound to
**An approved addition to a game** (branch `claude/game-continue-stages`): the change that builds it has a mark for its text. A mark is never read (`_rights_by_meaning` returns
nothing for it). The worker of that branch finds the change that proposed the addition (`asked_by` in the plan; same project, same account, the row's text digest equals the plan's) and calls
`rights_product.for_original(<that row's text>, <that row's rights evidence>, account_id=..., project_key=..., store=...)`. It refuses a mark, the decision of another request and one of another project or account.

The digest of the text, the project key and the account; the worker refuses a row whose record does not match. Answers are append only and hold the version and digest of the words shown, the language and
the time. A request cannot carry a decision: the item is made on the server. The confirmation is the customer's declaration (`verified: false`), not proof of a right.

## Flag and hosts
`off` (code default) | `owner` (`pricing.owner_account`) | `on`. Any other value stops the owner's requests with an error and is logged for everybody else, who keep the old gate. Off, and every other account: the old gate as it was.
1. Deploy the worker (`infra/worker-host/write-env.sh` sets `owner`). Alone it changes nothing.
2. Then set `OMNI_RIGHTS_BY_MEANING=owner` on the API (Vercel). It makes the decisions.

With the API alone, a decision is asked for and the old gate still stops the build. To turn it off: the API first.

## Limits
- Cost: the reading is one call for each distinct text, two when the first answer cannot be used; estimated at $0.01 to $0.03 a call (about 5k tokens in, 0.7k out). Then, on a build
  with a reference: about 500 tokens on each call; one rewrite for the game's line, and one for each other description that still names it (not measured: no live model was called);
  at most one repair round.
- A model that calls a protected use "general" is believed when its quote is right. Code proves that every flagged place was answered, not that the answer is wise.
- Whether the builder follows the rule is not proven without a live build. What it leaves in the text is found; a look-alike with no name is not.
- The look does not see: a name inside a finished picture; a name in an attribute (a share title, an alternative text); a title put together by code from parts; a longer script string
  without spaces that holds the name; Arabic joined letters. "May appear" can be a word of another meaning (מה + דורה in מהדורה).
- A name in a second place of the request that the reading did not explain is taken as the customer's own word: it is not looked for, and the line says it is in the product.
- With a failed reading nothing is sent back and no description is rewritten: the builder's rule is all there is.
- A return needs 1,800 s of the build's time and a repair round. A build driven by an approved plan (`OMNI_PLAN_DRIVEN`), a change, and a finished version that is only delivered get the look and no
  return: the record says `left` and so does the customer's line.
- If the reading takes the customer's own invented name for a reference, no code renames it. Outside the wrong quote it is his word and is left alone; if it stands only inside the quote the
  developer is asked, with the instruction to leave a name of the customer's own.
- The free preview of the hero, music and brand sketches are not behind the look at descriptions.
- The disclosure rules for synthetic people still run, and the checks of sexual content and of minors live elsewhere and are not touched.
