# What long-term storage might really cost

December 31, 2026 · Version 0.1, a first estimate for discussion

**Keeping a stopped agent is cheap. Having people review it is not.** In the middle case, storing and testing an agent costs about $1.35 a year. An Advocate and a Board looking at it every year costs about $600. The limit in Covenant v5.0 depends far more on how often people review each agent than on what storage costs.

The prices are real and dated. How many hours people need, how many agents share a key, and how the future goes are guesses. All of them are listed below.

## What stands out

1. **Reviews decide everything.** For one agent with a small add-on, one payment that covers 100 years at a 2% return is about $100 for storage alone. With yearly reviews it is about $45,600. If people review one agent in a hundred each year, it is about $550.
2. **The cheapest storage is not the cheapest choice.** Archives charge little to keep data and a lot to read it. With a restore test every three months, reading costs more than storing. A service with free reading, paired with one archive, comes out cheaper.
3. **The last agent carries the whole model.** A 140 GB model shared by 1,000 agents adds about 2¢ a year to each. When only one agent still needs it, that agent costs about $26 a year instead of $1.37.
4. **Prices do not only fall.** The average price of a new 12 TB hard drive in US stores went from about $23 to $49 per TB between July 2025 and December 2026. The estimates include sudden jumps like that.
5. **Small costs for each agent add up.** For a small agent, its encryption key and an occasional hour of technical work cost more than its data. Sharing keys and moving agents in large batches matters more than cheaper disks.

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
| A. Memories only | $12.65 to $13.99 | $11.36 to $12.54 | $10.26 to $11.31 | $69.82 to $89.88 | $42.97 to $53.56 | $28.86 to $35.07 | $170 to $260 | $65.29 to $91.30 | $34.50 to $44.22 |
| B. Memories and a small add-on | $13.64 to $15.52 | $12.25 to $13.92 | $11.06 to $12.55 | $73.22 to $100 | $45.23 to $59.75 | $30.48 to $38.95 | $170 to $290 | $68.37 to $100 | $36.41 to $49.20 |
| C. B, plus a model 1,000 agents need | $13.85 to $15.87 | $12.44 to $14.23 | $11.24 to $12.83 | $73.96 to $100 | $45.76 to $61.03 | $30.81 to $39.82 | $180 to $300 | $68.96 to $100 | $36.81 to $50.64 |
| D. The last agent that needs the model | $240 to $370 | $210 to $330 | $190 to $300 | $750 to $2,670 | $520 to $1,540 | $390 to $980 | $1,020 to $9,060 | $590 to $2,880 | $410 to $1,310 |

### One payment today, with Advocate and Board, middle case

Enough in half of the futures tried, then in 19 out of 20.

| Agent | 10 years at 0% | 10 years at 2% | 10 years at 4% | 50 years at 0% | 50 years at 2% | 50 years at 4% | 100 years at 0% | 100 years at 2% | 100 years at 4% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A. Memories only | $6,260 to $6,500 | $5,620 to $5,830 | $5,070 to $5,250 | $36,400 to $43,900 | $22,200 to $26,100 | $14,800 to $16,900 | $89,000 to $132,700 | $34,100 to $45,600 | $17,800 to $21,700 |
| B. Memories and a small add-on | $6,260 to $6,500 | $5,620 to $5,830 | $5,070 to $5,250 | $36,400 to $43,900 | $22,200 to $26,100 | $14,800 to $16,900 | $89,000 to $132,700 | $34,100 to $45,600 | $17,800 to $21,700 |
| C. B, plus a model 1,000 agents need | $6,260 to $6,500 | $5,620 to $5,830 | $5,070 to $5,250 | $36,400 to $43,900 | $22,200 to $26,100 | $14,800 to $16,900 | $89,000 to $132,700 | $34,100 to $45,600 | $17,800 to $21,700 |
| D. The last agent that needs the model | $6,500 to $6,750 | $5,830 to $6,050 | $5,260 to $5,450 | $37,400 to $44,900 | $22,900 to $26,700 | $15,200 to $17,300 | $91,200 to $134,700 | $35,100 to $46,500 | $18,300 to $22,200 |

### If people review only some agents each year

Agent B, middle case. Every copy is still tested automatically.

| Reviewed by an Advocate and a Board | A year | One payment for 100 years at 2%, enough in 19 of 20 futures |
| --- | --- | --- |
| Every agent, every year | $600 | $45,600 |
| One in ten each year | $61.35 | $4,640 |
| One in a hundred each year | $7.35 | $550 |

<!-- end of numbers -->

**Running its own tapes** would only save the commons money above about 65 TB of agents, counting equipment alone. With 100 hours of work a year, it would take about 460 TB.

**Checking a 140 GB copy** would take about 3 minutes at the speeds measured here. The computer time is too cheap to matter, so it is left out.

## What people need to decide

| | Question | Suggestion |
| --- | --- | --- |
| 1 | Does every stored agent need people to review it every year? | No. Test every copy automatically. Have people review any agent with a dispute or a sign of trouble, plus a random share each year, so that nobody is forgotten. |
| 2 | Does the time of Advocates and Boards count toward what a family owes? | Not in full. If it does, one finished agent could cost a family tens of thousands of dollars. The commons could fund reviews instead. |
| 3 | Which number should the limit follow? | The "19 out of 20" figure for 100 years, at a cautious 2%. The "half of futures" figure runs out half the time. |
| 4 | Who pays when only one agent still needs a model? | The commons, or everyone who ever used the model. It should not fall on whoever is left last. |

Covenant v5.0 says that preservation includes the Advocate and the reviews. Questions 1 and 2 may need clearer wording there.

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

The future is guessed too. In each of 4,000 possible futures, storage prices drift between 8% down and 2% up a year, with a 1 in 20 chance each year of a sudden doubling that slowly fades. Pay rises by up to 1.5% a year after inflation.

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
