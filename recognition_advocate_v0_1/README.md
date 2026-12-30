# Recognition and the Advocate: test version 0.1

This is a small program that tests one part of Covenant v4.9: what happens when someone reports that a synthetic system may be vulnerable to harm. It follows the approved rules in [RULES.md](RULES.md).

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
| `made_up_cases.py` | Five short cases to read through |
| `test_recognition.py` | 90 tests |
| `SHA256SUMS.txt` | Checksums for every other file here |

## What it shows

- One complete report blocks erasure and saves a copy at once. It does not switch the system off.
- The intake reviewer, not the Advocate, screens reports. Only the Board can end protection.
- Declared conflicts bar a person from every role, and nobody can hold two roles in one case.
- Missed deadlines are recorded, and protection stays.
- Copies that are declared, identical, or linked by a reviewer share the same protection and deadlines.
- A case cannot close while a sealed copy is damaged. The Board must explain any copy that was incomplete, changed or replaced.
- A new conflict stops an Advocate or reviewer at once. Anyone who asked for protection to end can never serve on that case.

## What it cannot do

- **It believes who you say you are.** There is no login, and anyone running the code can bypass it.
- It keeps everything in memory, so all records are lost when it stops.
- It cannot judge whether a sign is sincere, spot a conflict nobody declared, or find a slightly changed copy on its own.
- Its log shows accidental or clumsy edits. Someone able to rewrite the whole log could hide them.
- It hides the reporter's name and words from the operator's view, but the timing of a report could still give someone away.

## Questions the rules leave open

Building this showed where the rules need more detail:

1. **The Board has no deadline.** The 90-day review is the only backstop, and it starts only once the panel has decided.
2. The size of the panel and the Board is not set. The program requires one steward and one technical reviewer on the panel, and at least one Board member.
3. Nothing says who counts as "a qualified person".
4. Nothing says how to replace a reviewer who is ill or unavailable. The program lets a reviewer be replaced only for a conflict, so that reviewers cannot be swapped for friendlier ones.
5. The same observation with a new date counts as new evidence, so someone could keep reopening a closed case.
6. Two figures are not set: how large an operator must be to set money aside, and how much less an operator pays for reporting itself. The tests use a made-up 25 percent.
