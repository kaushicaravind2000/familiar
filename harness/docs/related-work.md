# Related work

Ideas this harness uses or answers, and how sure we are of each citation.

**Status: these were gathered from web-search excerpts and background knowledge. The primary papers have not been read
for this repository yet** (the build environment could not reach arXiv). Verify each entry before citing it elsewhere,
then tick it.

## Used in the harness

- [ ] **Adding Error Bars to Evals** (Miller, 2024; arXiv 2411.00640). Report standard errors, cluster related questions,
  compare systems with paired differences, check power. `stats.py` follows these ideas. (Summary from the abstract and
  excerpts.)
- [ ] **MTRAG** (Katsis et al., IBM, TACL 2025; arXiv 2501.03468). A human-built multi-turn RAG benchmark; later turns and
  unanswerable questions are harder; compares last-turn retrieval with query rewriting. The Ask cases (follow-ups, a
  refusal case, scored apart from first questions) and the "naive versus planned" comparison are the same idea.
- [ ] **BEIR** (Thakur et al., 2021). The standard layout for retrieval datasets; `from-beir` reads it.

## Context for the limits

- [ ] **MTEB** and its critiques (averages dominated by task types with many datasets; models can be tuned to the
  benchmark; thin long-document coverage). Why this harness reports per tag and keeps a private seed.
- [ ] **RTEB** (public plus private retrieval sets, and the gap between them as a contamination signal). The generated
  suite with a seed you keep to yourself is the same idea at small scale.
- [ ] **On the Theoretical Limitations of Embedding-Based Retrieval** (Weller et al., 2025; arXiv 2508.21038). A fixed-size
  vector cannot represent every top-k set. Not tested here yet; a tag of combinatorial queries would probe it.
- [ ] **ViDoRe** (Faysse et al., 2024; later versions) and **MMEB**. Reference benchmarks for page images and
  multimodal embeddings. Not covered by this harness yet (see the limits in method.md).
- [ ] **Judge reliability** (several 2026 preprints on position and length bias, and on judge choice changing trained
  policies). Why the rubric is programmatic and a judge, if added, is only a second opinion. Titles and numbers
  unverified.
- [ ] **Verifiable rewards** (RLVR). The `facts` / `forbid` / `gold` / `none` rubric is a programmatic verifier and could
  serve as a reward for tuning; that is not built.
- [ ] **PersonaBench** (Salesforce, ACL Findings 2025). Synthetic personal documents with hidden ground truth: the closest
  published relative of the generated suite.

## Frameworks

- **Inspect** (UK AI Security Institute): an eval is a dataset, a solver and a scorer, with a log viewer. This harness
  has the same split (system, trace, scorer). An Inspect adapter is not built.
- **lm-evaluation-harness**, **DeepEval**, **Ragas**, **Promptfoo**: general or application-level frameworks. None found
  that targets on-device, multimodal file search; that is the gap this harness fills, as far as we know.
