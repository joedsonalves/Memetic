---
tags: [method, data, archive, reproducibility]
date: 2026-09-21
---

# There is no treated database

## The question

> "Entendi que [o arquivo] é a base, mas pelo que vi você tratou essa base
> para treinar a estratégia. Quando eu quiser fazer novos testes, como devo me
> referir a esse db tratado?"

There isn't one, and there deliberately is not going to be one.

## Why not

A treated database is a **second ruler**. The moment it exists, a measurement
can be made against it that cannot be reproduced against the run it came from,
and the two will disagree the first time somebody changes the treatment. That
is [[One ruler per trade]] at the level of the research rather than the trade,
and it is the rule that has already cost the most in this project.

There is a second reason. Every treatment here is a **judgement** — what
counts as a spike, how long the label window is, whether an overlapping
decision point counts once or a hundred times. Baking those into a file makes
them invisible. Leaving them in code makes them arguable, testable, and
visible in a diff.

## So where does the treatment live

| step | where |
|---|---|
| drop retraced spikes and pool switches | `replay.despike` |
| label a moment by its next 30 minutes | `train.samples` |
| refuse a feature that reads the future | `train.Guarded` |
| score a rule on data it never saw | `train.walk_forward` |
| **count each token once** | `study.by_token` |
| **split by token, not by the clock** | `study.disjoint_split` |

The last two are in `study.py` rather than a scratchpad specifically because
they are what turned a +18pp moving-average result into −0.3pp
([[The impressive number was how I counted]]). A measurement that convincing
has to be re-runnable by somebody who doubts it.

## How to refer to a run, then

**By its archive file.** That is the base, and it is the only base.

```
python -m metic.study --db data/archive/memetic-run2-clean-collection-20260921-174213.db --what shape
python -m metic.study --db data/archive/memetic-run2-clean-collection-20260921-174213.db --what tickers
python -m metic.study --db data/archive/memetic-run2-clean-collection-20260921-174213.db --what entry
python -m metic.study --what all        # the live database
python -m metic.archive --list          # what runs exist
```

Every figure in [[What the moving averages actually say]],
[[One ticker, seventeen contracts]] and
[[The entry filter, stacked and validated]] comes back out of those three
commands. If one of them stops matching its note, the note is wrong or the
code changed, and either way it is worth knowing.

## The one thing to be careful of

`--what entry` counts **per observation**, which is right: one observation is
one look at one token. `--what shape` counts **per token**, because its
decision points overlap.

Getting that backwards is not a rounding error. It is the difference between
+18pp and −0.3pp on the same data.
