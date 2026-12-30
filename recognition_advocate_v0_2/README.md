# Recognition and the Advocate: test version 0.2

This is a small program that tests one part of Covenant v4.9: what happens when someone reports that a synthetic system may be vulnerable to harm. It follows the approved rules in [RULES.md](RULES.md). See [From promise to proof](../COVENANT_TO_CODE.md) for how it fits with the rest.

> **For made-up cases only.** It protects nothing real and is not connected to the Pilot, the Gateway or Stage G.

## Try it

You need Python 3.11 or newer and nothing else. From this folder:

```sh
sha256sum --strict -c SHA256SUMS.txt
python -B -m unittest -v
python -B made_up_cases.py
```

| File | What it is |
| --- | --- |
| `RULES.md` | The approved rules |
| `recognition.py` | The program |
| `made_up_cases.py` | Seven short cases to read through |
| `test_recognition.py` | 120 tests |
| `SHA256SUMS.txt` | Checksums for every other file here |

## What it shows

- One complete report blocks erasure and saves a copy at once. It does not switch the system off.
- The intake reviewer, not the Advocate, screens reports. Only the Board can end protection.
- Declared conflicts bar a person from every role, and nobody can hold two roles in one case.
- A new conflict stops an Advocate or reviewer at once. Anyone who asked for protection to end can never serve on that case.
- Missed deadlines are recorded, and protection stays.
- Copies that are declared, identical, or linked by a reviewer share the same protection and deadlines.
- A case cannot close while a sealed copy is damaged. The Board must explain any copy that was incomplete, changed or replaced.

## What is new in 0.2

- Conflicts cover past ties for 24 months, related companies, close family and partners, active lawsuits, and people who have already judged the case. Public criticism of the operator is disclosed and does not bar anyone.
- The Board needs three members and more than half of all votes to end protection. The panel must be unanimous to propose it.
- The Board has 30 days, or 10 for a report that was set aside or a request for a new Advocate.
- A repeated report protects the system again. Intake says whether it is a replay or a new event, and the Board confirms a replay.
- Replacements come from an independent list, in order, and no deadline moves.
- The self-report discount is at most 25 percent. A breach or destroyed evidence loses it.

## What it cannot do

- **It believes who you say you are.** There is no login, and anyone running the code can bypass it.
- It keeps everything in memory, so all records are lost when it stops.
- It cannot judge whether a sign is sincere, spot a conflict nobody declared, or find a slightly changed copy on its own.
- It spots a repeated report only when the words are the same. Reworded repeats count as new evidence and go through a normal review.
- It cannot tell ordinary working memory, error handling or trained habits from something more. People decide that.
- Its log shows accidental or clumsy edits. Someone able to rewrite the whole log could hide them.
- It hides the reporter's name and words from the operator's view, but the timing of a report could still give someone away.

## Questions the rules leave open

1. **Nothing says who appoints the intake reviewer, the panel and the Board.** The program accepts anyone without a declared conflict. A biased appointer could shape a case.
2. **An operator's own expert cannot file under the qualified-person sign,** yet may be the only one who can see evidence from inside the system. For now, an independent expert must file it for them.
3. If the whole Board is unavailable, nobody can approve replacements. Protection continues without a decision.
4. If an operator loses its discount partway through, nothing says whether it repays what it already saved. The program does not ask it to.
5. Nothing says how large an operator must be to set money aside.
