# Method

What the harness measures, how it decides, and where it can mislead.

## Cases and the rubric

A **case** has a known right answer. The **rubric** is programmatic: it marks an answer from rules, not from a model's
opinion. Programmatic checks are reproducible and cannot be talked round; a judge model is not and can (it can favour
the first answer it sees, or the longer one). If a judge is added later it is a second opinion, calibrated against
these, never the ground truth.

**Search** (a port of `fam eval`):
- *Recall@k*: share of the right files in the top k (divided by min(files, k), so one right answer at rank 1 is full marks at k=1).
- *MRR*: 1 / rank of the first right file. *nDCG@10*: all right files, discounted by rank.
- *Margin*: best right score minus best wrong score. Rank 1 can be a narrow win; margin shows how narrow.
- *Location*: the hit points to the right page, or to the right moment (a sound window counts when at least half of it
  lies in the range; a video frame within 3 s).
- *Must not appear*: copies in dependency or hidden folders. Checked in the top ten when something is expected, anywhere otherwise.

**Ask** (a port of `fam converse-eval`): every fact group must appear (any alternative); no forbidden claim; the answer
cites a gold file; "not in the files" turns need a refusal; a copy of the last answer is wrong even if it contains the
facts. Numbers are compared with thousands separators removed and curly quotes straightened.
Follow-ups are reported apart from first questions: they are what conversation handling is for.

## Statistics

An eval is a sample of the questions a person might ask, so a score is an estimate.

1. **Paired**: both systems answer the same cases and the differences are compared, which cancels how hard each case is.
2. **Clustered**: cases that are not independent are resampled together (turns of one conversation, near-duplicate
   files). Treating 90 turns of 30 conversations as 90 observations makes the interval too narrow, and a test checks this.
3. **Bootstrap**: 10,000 resamples of clusters give a 95% interval; a separate cluster-robust standard error gives the
   **minimum detectable effect**, (1.96 + 0.84) × SE: the smallest true difference this set would catch 80% of the time.
4. **Verdict**: *better* or *worse* if the interval excludes zero; otherwise *can't tell*, with that minimum. A set too
   small to see a change can't show there is none.
5. Fewer than 8 independent cases in a tag: no interval is shown.

The calibration is tested: with two identical systems and noise only, the interval excludes zero about 5% of the time.

References: Miller, *Adding Error Bars to Evals* (2024) for clustering, pairing and power. These are the ideas used; no
code is taken from it. Other work cited in related discussions has not been re-checked from the primary papers in this
repository yet, so none is cited here.

## The generated suite

A seed picks the facts (deposits, dates, ticket numbers) in about a dozen documents, so the same seed builds the same
bytes and another seed builds different answers. It has paraphrased queries (meaning, not words), exact codes,
near-duplicate documents, facts on known PDF pages, copies in folders a system must not read, and Ask conversations
including follow-ups that need the previous turn and one question the files can't answer.

## Reading the app's own runs

`import-fam` turns `fam eval --json` and `fam converse-eval --json` into harness reports, matched by question text, so the
app's numbers and a Python run on the same cases can be compared. The Python scorers are a port of the Swift ones; a test
compares them on one ranking worked out by hand from the Swift formulas. A full parity run on real `fam eval` output (the
same index scored both ways) still needs the app built on a Mac.

## Limits

- **Synthetic and small.** About 16 search cases and 7 Ask turns. It catches regressions and compares settings; it does
  not say how a system does on someone's real files. Per-tag results are descriptive only.
- **Written by the people who built the system.** Cases can unconsciously suit it. Add cases from real failures, and keep
  a held-out set you never publish.
- **Text, PDF and Word only for now.** Pictures, audio and video need a multimodal system and are reported as not supported.
- **Substring matching on facts is brittle.** A right answer in unexpected words is marked wrong. Read the misses.
- **Ask is sampled.** One run is one draw; use `--repeat` and compare with intervals.
- **The reference pipeline is plain.** The llama-server adapter retrieves five passages and prompts once. A better
  pipeline will score higher, so a number measures model plus pipeline.
- **Margin** is computed from the returned list (default 20), not the full ranking as in `fam eval`.
