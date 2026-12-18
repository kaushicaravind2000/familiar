# familiar-eval

An evaluation harness for **local search and question answering over files**. It scores any embedding or chat model on
the same cases, says whether one run is really better than another or whether you can't tell, and runs anywhere
Python does. Nothing leaves your machine.

It is part of [Familiar](../README.md) but does not need it: point it at any model behind an OpenAI-style API
(llama.cpp's `llama-server`, Ollama, vLLM, LM Studio, a hosted endpoint), or at nothing at all.

## Try it in one minute (no model, no download)

```sh
cd harness
uv venv --python 3.12 && uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/familiar-eval quick
```

That builds a small made-up folder of documents with known answers, runs a plain keyword baseline (BM25) on it, and
prints a report: which questions it got right, which it missed and what it returned instead.

## Test your own model

```sh
# 1. Serve your models (any GGUF; EmbeddingGemma's prompts are the default)
llama-server -m embeddinggemma-300m.gguf --embeddings --port 8081
llama-server -m your-chat-model.gguf --port 8082

# 2. Run, then compare with the baseline
familiar-eval run testbed --system llama-server --embed-url http://127.0.0.1:8081 \
    --chat-url http://127.0.0.1:8082 --label mine --out runs/mine
familiar-eval compare runs/quick-bm25/report.json runs/mine/report.json
```

A different embedding model needs its own prompts: `--doc-prompt 'passage: {text}' --query-prompt 'query: {text}'`.
Search only? Leave out `--chat-url`; Ask is then reported as not supported, not as failed.

## Reading the result

An example of what `compare` prints (made-up numbers):

```
Verdict: BETTER  —  MRR (all, 16 cases): +0.141 (95% interval +0.047 to +0.239, 16 cases in 14 groups)
```

- **better / worse**: the 95% interval leaves out zero. **can't tell**: it doesn't, and the report says how small a
  change this set could have detected. A small difference on a small set is usually noise.
- Cases that aren't independent (two insurance policies, the turns of one conversation) are resampled together, so the
  interval isn't too narrow.
- Tags with fewer than 8 independent cases get no interval at all.
- *Not supported* (pictures for a text-only model, Ask without a chat model) is left out of the scores. A missing ability
  is not a wrong answer.

## Commands

| | |
|---|---|
| `quick` | build the testbed if needed, run the baseline, print the report |
| `testbed build DIR [--seed N]` / `testbed check DIR` | write the generated testbed; check nothing in it changed |
| `validate CASES.json` | check a cases file (and, with `--corpus`, that the files it names exist) |
| `run DIR --system bm25\|llama-server\|familiar` | run and save `trace.json` (raw answers), `report.json` (scores) and `report.html` |
| `score TRACE DIR` | score a saved trace again, without running any model |
| `compare A B` | paired, clustered comparison with a verdict |
| `show REPORT` / `report REPORT -o F.html` | print a report / write a self-contained HTML page (`--baseline A.json` adds the comparison) |
| `gate A B` | for CI: exit 1 if B is *clearly* worse than A (never on noise), or if the runs aren't comparable (different suite digests, or no cases in common) |
| `init FOLDER` | a starter cases file for your own files; fill in the questions, then `run --corpus FOLDER --cases FILE` |
| `fetch REPO… --out DIR` | download Hugging Face datasets, pinned to a commit and checksummed |
| `from-beir SRC OUT` | turn a BEIR-format retrieval dataset (SciFact, NFCorpus…) into a testbed |
| `import-fam REPORT` | read `fam eval --json` / `fam converse-eval --json`, so the app's own runs compare with anything else |

## What is in a run

- **trace.json**: every raw answer. Scoring is separate from running, so a trace can be re-scored after a rule changes.
- **report.json**: metadata (system, model names and settings, testbed digest, git commit, platform) and a score per
  case. `schema_version` is checked on load.
- The testbed has a `MANIFEST.json` of checksums over the corpus *and* the case files; `run` refuses a folder that
  has changed, because scores from different files or different questions can't be compared. The suite digest in a
  report covers both too, and `score` refuses a trace recorded on a different digest (`--no-verify` overrides).
  A seed picks the facts: the same seed gives the same bytes.

## Other things to test

- **Familiar itself:** `--system familiar --fam .build/release/fam` drives the app's real search through its `fam` tool
  with a private index, scored by the same rubric (search only; Ask is scored by `fam converse-eval`, read it with
  `import-fam`).
- **Your own files:** `familiar-eval init ~/Documents`, replace each `TODO: …` with what you would really type, then
  `run --corpus ~/Documents --cases my-cases.json`. Nothing leaves your machine. Keep these results apart from the
  generated suite's.
- **A public benchmark from Hugging Face:**

  ```sh
  familiar-eval fetch BeIR/scifact BeIR/scifact-qrels --out data/scifact
  familiar-eval from-beir data/scifact testbed-scifact --max-docs 2000 --max-queries 100
  familiar-eval run testbed-scifact --system llama-server --embed-url …
  ```

  `fetch` shows each dataset's licence before downloading, pins the commit and records a SHA-256 for every file in
  `fetch.lock.json`. Fetch again later and you get the same commit, or an error if the bytes changed (`--update` takes
  the newest). Files over 2 GB are refused (`--max-mb`), `--include 'corpus*' '*.tsv'` picks files, and a gated dataset
  needs `HF_TOKEN` (sent only to the Hub). Public sets may be in a model's training data, so read their scores beside the
  generated ones. **Not yet run against the live Hub**: it was built and tested against a fake Hub. The two names above
  are typical BEIR repos; if a dataset's layout isn't recognised, `from-beir` says which file it couldn't find.
- **A held-out set:** the generated testbed builds from a seed. Build one with a seed only you know
  (`testbed build private --seed 4711`) and never publish its cases: no model can have seen those answers.

## Add your own cases

Cases are JSON and the format is Familiar's own (`../evals/core.json`, `../evals/conversations.json`, both validate
unchanged). A search case lists the files that are right (`file.pdf#3` for a page, `file.m4a@30-60` for seconds),
files that must not appear, a tag, and optionally `why` (what it guards against) and `cluster` (cases that share one
aren't independent). An Ask turn lists `facts` (every group must match; any alternative will do), `forbid`, `gold`
files it must cite, or `none` (not in the files: the right answer is "I couldn't find that").

`familiar-eval validate my-cases.json --corpus my-folder` catches a misspelled path before a run.

## Add a system

Any object with `index(corpus)`, `search(query) -> [Hit]` and optionally `ask(...)` (see `systems/base.py`; `bm25.py`
is the short example). Raise `Unsupported` for a case it can't do.

## Tests

```sh
.venv/bin/python -m pytest -q       # 67 tests, ~3 s, no models
```

The method, and what this harness cannot tell you, are in [docs/method.md](docs/method.md).
