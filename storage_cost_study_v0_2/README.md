# What long-term storage might really cost

December 31, 2026 · Version 0.2, a corrected estimate for discussion. [Version 0.1](../storage_cost_study_v0_1) is unchanged.

**Keeping a stopped agent is cheap. Having people review it is not.** In the middle case, storing and testing a small agent costs about $1.35 a year. An Advocate and a Board looking at it every year costs about $600. Reviewing it once in 10 years, plus 1 in 100 at random, brings the total to about $67 a year.

The prices are real and dated. How many hours people need, how many agents share a key, and how the future goes are guesses. **The guesses matter more than anything else here,** so these numbers are not ready to become a limit.

## What stands out

1. **Reviews decide everything.** One payment that covers a small agent for 100 years at a 2% return is about $90 for storage alone. With yearly reviews it is about $45,800. With a review once in 10 years, plus 1 in 100 at random, it is about $5,120.
2. **Random reviews alone miss many agents.** At 1 in 100 a year, about 37% of agents would never be reviewed in 100 years. A longest gap between reviews closes that hole.
3. **The guesses matter more than future prices.** For a small agent, that same storage payment is about $12 in the low case and $2,190 in the high one. Most of the difference is whether agents share encryption keys, and how much technical work each one needs.
4. **The last agent carries the whole model.** A 140 GB model shared by 1,000 agents adds about 2¢ a year to each. When only one agent still needs it, that agent costs about $26 a year instead of $1.37.
5. **The cheapest storage is not the cheapest choice.** Archives charge little to keep data and a lot to read it. With a restore test every three months, reading costs more than storing. A service with free reading, paired with one archive, comes out cheaper.
6. **Prices do not only fall.** The average price of a new 12 TB hard drive in US stores went from about $23 to $49 per TB between July 2025 and December 2026. The estimates include sudden jumps like that.

## What changed since version 0.1

| Found by | Problem in 0.1 | Now |
| --- | --- | --- |
| Peer | A hidden half a percent of growth a year in every future price | Removed |
| Peer | Keys and running the model rose and fell with hard drive prices | Keys stay flat. Computing has its own trend and its own shocks |
| Peer | Sending out the first copies looked free | The agent starts at one company and pays to send its data to another. For a 140 GB model that is about $13, once |
| Peer | Own tapes were compared without tests on one side, or a server and a vault on the other | Both sides are complete |
| Peer | Minimum storage times were listed but not used | Used. They cost nothing here, because data moves only every 10 years |
| Claude | It said a random share would mean that nobody is forgotten. That was wrong | A longest gap between reviews is compared with random reviews |
| Claude | Only the middle case was shown for one payment | Low and high cases are shown too |

Together these lower the cautious 100-year storage payment from about $100 to $90 for a small agent, and from $2,880 to $1,850 for the last agent that needs a model. The main conclusion does not change.

## The numbers

"Storage only" covers storage, restore tests, keys, moves to new formats, technical work and checking that the model still runs. Every agent has two copies with two different companies. Money is in today's dollars, and returns are after inflation.

<!-- numbers: written by cost_model.py -->

### What one agent costs in a year

| Agent | Storage only: low | mid | high | With Advocate and Board: low | mid | high |
| --- | --- | --- | --- | --- | --- | --- |
| A. Memories only | 7¢ | $1.24 | $39.00 | $100 | $600 | $3,040 |
| B. Memories and a small add-on | 16¢ | $1.35 | $39.47 | $100 | $600 | $3,040 |
| C. B, plus a model 1,000 agents need | 18¢ | $1.37 | $39.73 | $100 | $600 | $3,040 |
| D. The last agent that needs the model | $14.91 | $25.51 | $300 | $110 | $630 | $3,300 |

### Where the money goes, a year, middle case

| Agent | Storage | Restore tests | Moves | Keys | Running the model | Technical work | Advocate and Board |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A. Memories only | under 1¢ | under 1¢ | under 1¢ | 24¢ | none | $1.00 | $600 |
| B. Memories and a small add-on | 10¢ | 1¢ | under 1¢ | 24¢ | none | $1.00 | $600 |
| C. B, plus a model 1,000 agents need | 11¢ | 1¢ | under 1¢ | 24¢ | under 1¢ | $1.00 | $600 |
| D. The last agent that needs the model | $13.43 | $1.84 | under 1¢ | 24¢ | $9.00 | $1.00 | $600 |

### One payment today, storage only, middle case

Enough in half of the futures tried, then in 19 out of 20.

| Agent | 10 years at 0% | 10 years at 2% | 10 years at 4% | 50 years at 0% | 50 years at 2% | 50 years at 4% | 100 years at 0% | 100 years at 2% | 100 years at 4% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A. Memories only | $12.84 to $13.23 | $11.52 to $11.86 | $10.39 to $10.69 | $73.06 to $85.28 | $44.75 to $51.01 | $29.89 to $33.32 | $170 to $250 | $67.74 to $86.57 | $35.69 to $42.09 |
| B. Memories and a small add-on | $13.92 to $14.59 | $12.50 to $13.09 | $11.29 to $11.81 | $76.91 to $89.61 | $47.34 to $53.94 | $31.80 to $35.49 | $180 to $250 | $71.10 to $90.03 | $37.76 to $44.28 |
| C. B, plus a model 1,000 agents need | $14.15 to $14.89 | $12.71 to $13.36 | $11.48 to $12.06 | $77.76 to $90.81 | $47.93 to $54.78 | $32.21 to $36.03 | $180 to $260 | $71.88 to $90.82 | $38.20 to $44.83 |
| D. The last agent that needs the model | $250 to $340 | $220 to $300 | $200 to $270 | $810 to $1,890 | $560 to $1,150 | $410 to $750 | $1,200 to $5,150 | $660 to $1,850 | $440 to $930 |

### One payment today, with Advocate and Board, middle case

Enough in half of the futures tried, then in 19 out of 20.

| Agent | 10 years at 0% | 10 years at 2% | 10 years at 4% | 50 years at 0% | 50 years at 2% | 50 years at 4% | 100 years at 0% | 100 years at 2% | 100 years at 4% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A. Memories only | $6,270 to $6,500 | $5,620 to $5,830 | $5,070 to $5,250 | $36,700 to $44,000 | $22,400 to $26,100 | $14,900 to $16,900 | $90,300 to $133,400 | $34,500 to $45,800 | $17,900 to $21,800 |
| B. Memories and a small add-on | $6,270 to $6,510 | $5,630 to $5,830 | $5,070 to $5,250 | $36,700 to $44,000 | $22,400 to $26,100 | $14,900 to $16,900 | $90,300 to $133,400 | $34,500 to $45,800 | $17,900 to $21,800 |
| C. B, plus a model 1,000 agents need | $6,270 to $6,510 | $5,630 to $5,830 | $5,070 to $5,250 | $36,700 to $44,000 | $22,400 to $26,100 | $14,900 to $16,900 | $90,300 to $133,400 | $34,500 to $45,800 | $17,900 to $21,800 |
| D. The last agent that needs the model | $6,510 to $6,750 | $5,840 to $6,060 | $5,270 to $5,460 | $37,600 to $44,900 | $22,900 to $26,700 | $15,300 to $17,300 | $91,800 to $135,000 | $35,200 to $46,500 | $18,400 to $22,200 |

### If people review only some agents each year

Agent B, middle case. Every copy is still tested automatically.

| Reviewed by an Advocate and a Board | A year | One payment for 100 years at 2%, enough in 19 of 20 futures | Chance that nobody ever reviews an agent in 100 years |
| --- | --- | --- | --- |
| Every agent, every year | $600 | $45,800 | none |
| Every agent once in 10 years, plus 1 in 100 at random | $67.35 | $5,120 | none |
| Every agent once in 10 years | $61.35 | $4,660 | none |
| Every agent once in 25 years | $25.35 | $1,920 | none |
| 1 in 10 at random, no longest gap | $61.35 | $4,660 | under 1% |
| 1 in 100 at random, no longest gap | $7.35 | $550 | 37% |

### How much the guesses matter

One payment for 100 years at 2%, enough in 19 of 20 futures. Routine reviews are every agent once in 10 years, plus 1 in 100 at random.

| Agent | Storage only: low | mid | high | With routine reviews: low | mid | high |
| --- | --- | --- | --- | --- | --- | --- |
| A. Memories only | $4.87 | $86.57 | $2,180 | $840 | $5,120 | $27,300 |
| B. Memories and a small add-on | $11.72 | $90.03 | $2,190 | $850 | $5,120 | $27,300 |
| C. B, plus a model 1,000 agents need | $12.83 | $90.82 | $2,200 | $850 | $5,120 | $27,300 |
| D. The last agent that needs the model | $1,170 | $1,850 | $22,400 | $1,830 | $6,090 | $42,500 |

<!-- end of numbers -->

A review once in 10 years is counted as a tenth of a review each year.

**Running its own tapes** would save the commons money above about 66 TB of agents, counting equipment, rack space and a vault. With 100 hours of work a year, it would take about 160 TB. Both sides include a restore test every three months. The vault price is an older list price that its seller no longer shows, so treat this comparison as rough.

**Checking a 140 GB copy** would take about 3 minutes at the speeds measured here. The computer time is too cheap to matter, so it is left out.

## What Sal has decided

On December 31, 2026, Sal agreed with these as the basis for future Covenant wording:

1. Every copy is tested automatically. People review every dispute, warning sign, failed test and unfunded copy in quarantine, and a share of the rest.
2. A family that did nothing wrong is not billed for yearly reviews.
3. A limit follows the "19 out of 20" figure for 100 years at 2%, once the numbers are good enough.
4. A model that several agents need is paid for together. It never falls on whoever is left last.

A longest gap of 10 years, and who pays when an agent refuses or objects, are proposed for Covenant v5.1 and not decided.

## Before any limit is set

- **Measure the shared work.** How many agents can safely share one key, and how much technical work one agent really needs, decide most of the storage cost.
- **Try a few real reviews** with made-up cases, to replace the guessed hours.
- **Repeat the prices** on another date.

## What was guessed

| Guess | Low | Middle | High |
| --- | --- | --- | --- |
| Restore tests a year, for each copy | 1 | 4 | 4 |
| Tests send the data outside the provider | No | No | Yes |
| Agents that share one encryption key | 1,000 | 100 | 1 |
| Years between moves to a new format or provider | 10 | 10 | 10 |
| Technical hours for each agent at each move | 0.01 | 0.1 | 1 |
| Times a year the model is loaded to see that it still runs | 1 | 1 | 4 |
| Hours for each load | 0.5 | 1 | 2 |
| Advocate hours a year | 1 | 3 | 8 |
| Board hours a year, all members together | 1 | 3 | 12 |

Pay runs from $50 to $150 an hour. There are no real Advocates, so this uses what US courts pay guardians ad litem, who speak for people who cannot speak for themselves. As a check, Waukesha County in Wisconsin pays a flat $300 for one uncontested annual review.

The future is guessed too. In each of 4,000 possible futures, storage prices drift between 8% down and 2% up a year, with a 1 in 20 chance each year of a sudden doubling that fades over a few years. Computing prices do the same, separately. Pay rises by up to 1.5% a year after inflation. The price of a key stays flat.

"19 out of 20" covers only these futures. It does not cover a wrong guess in the table above.

## What this does not cover

- **Whether an agent could be woken.** Loading the model shows that the model still runs. It is done without the agent's memories, so no one is woken. It does not show that the agent would still be itself.
- **Private models.** If only one company has the model, no price here buys it.
- **Rare and large costs,** such as a provider closing, a legal dispute, or losing a key.
- **Much larger agents or models.** Storage, tests and moves grow in step with size, so a model ten times as large costs about ten times as much to keep.
- **Discounts, taxes and prices outside the US.** Microsoft's prices could not be read from its own page, so it is not in the model.
- **What the limit should be.** That is a decision for people. These numbers only give a range.

## Check it yourself

```sh
python measure.py > measured.json    # times the real work, about 2 minutes and 10 GB of free space
python cost_model.py                 # rewrites the tables above and results.json
python -m unittest -v
```

It needs only Python 3.11 or newer. Every price and its source is in `prices.json`.

*Prepared by an AI reviewer (Claude). No accounts were opened and nothing was bought. Made-up files were used throughout.*
