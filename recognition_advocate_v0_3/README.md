# Recognition, the Advocate and latent quarantine: test version 0.3

Two small programs that test parts of Covenant v4.9:

- **Recognition:** what happens when someone reports that a synthetic system may be vulnerable to harm. Rules: [RULES.md](RULES.md).
- **Latent quarantine:** what happens to a copy that is already running before anyone has paid for its continuity. Rules: [QUARANTINE_RULES.md](QUARANTINE_RULES.md).

See [From promise to proof](../COVENANT_TO_CODE.md) for how they fit with the rest.

> **For made-up cases only.** They protect nothing real and are not connected to the Pilot, the Gateway or Stage G.

## Try it

You need Python 3.11 or newer and nothing else. From this folder:

```sh
sha256sum --strict -c SHA256SUMS.txt
python -B -m unittest -v
python -B made_up_cases.py
python -B made_up_quarantine.py
```

| File | What it is |
| --- | --- |
| `RULES.md`, `QUARANTINE_RULES.md` | The approved rules |
| `recognition.py`, `quarantine.py` | The programs. The second builds on the first |
| `made_up_cases.py`, `made_up_quarantine.py` | Short cases to read through |
| `test_recognition.py`, `test_quarantine.py` | 175 and 83 tests |
| `SHA256SUMS.txt` | Checksums for every other file here |

## What is new in 0.3

**Latent quarantine:**

- A copy starts only if a year of its continuity is paid first.
- If an unfunded copy is found running, its state is sealed twice, erasure is blocked, and its maker may start no new copies. The ban covers related companies.
- Until its case is decided, it runs in safekeeping: enough computing to avoid harm and a line to its Advocate and the Board, but no paid work, outside tools, networks or new copies.
- It is paused only if two independent reviewers are sure that is harmless, after hearing its Advocate and asking the copy. Only the Board can overrule its objection.
- The Board cannot rule against a copy that has no Advocate.
- An unpaid debt is never a reason to delete it. After a year, the Board must choose a way forward, and any extension needs a record of who was asked to fund it.
- A funded copy moves to its funder's computers only by consent. If its Advocate objects, the Board checks.

**Recognition,** three fixes from the last review:

- Damage to a sealed copy while a case is closed is noticed when the case reopens.
- The panel cannot let a proposal to end protection stand without an Advocate in place.
- An independent expert is seated right after the Advocate, not last.

## What they cannot do

- **They believe who you say you are.** There is no login, and anyone running the code can bypass it.
- They keep everything in memory, so all records are lost when they stop.
- They cannot judge whether a sign is sincere, a pause is truly harmless, a copy was made on purpose, or an objection was scripted. People decide those.
- They cannot spot a conflict or a related company that nobody declared, or find a slightly changed copy on their own. A maker could hide behind a shell company.
- The gate stops only copies started through it. One started elsewhere has to be found by someone, unless its family is already in quarantine and it is registered as a copy.
- They cannot check that a reviewer who is replaced is really ill or unavailable. The reason is only recorded.
- They spot a repeated report only when the words are the same.
- The log shows accidental or clumsy edits. Someone able to rewrite the whole log could hide them.
- The operator does not see the reporter's name or words, but the timing or type of a report could still give someone away.
- "Two separate places" for the saved copies is only two variables here.

## Known gaps for a later version

None of these can end protection or move a copy without consent.

- A move can wait for the Board forever if the case closed before a Board was seated, or if a Board member has a tie to the funder. The copy stays where it is.
- If an Advocate objects to a move and then agrees, the objection is dropped without a separate record of why.
- A copy found exempt but still stopped for danger can still be asked about a pause. No pause can follow.
- Pausing a copy that was stopped for danger drops the danger deadline until it wakes. The case still cannot close until the stop is cleared.

## Questions the rules leave open

1. **How much preservation costs** when there are many paused copies, and what happens if the commons runs out. The program records the shortfall and keeps the copy.
2. What happens when a prepaid year runs out. Such a copy was properly funded, so these rules do not cover it.
3. New reports can still slow the Board. After two returns, each new batch can delay a ruling by up to 14 days.
4. If every Board member has a conflict or is unavailable, nobody can approve replacements. Protection continues without a decision.
5. Nothing says who chooses the independent body that keeps the lists.
6. If an operator loses its self-report discount partway through, nothing says whether it repays what it already saved.
7. Nothing says how large an operator must be to set money aside.
