"""Any embedding or chat model behind an OpenAI-style HTTP API: llama.cpp's `llama-server`, Ollama, vLLM, LM Studio,
or a hosted endpoint. Standard library only (urllib), so nothing extra to install.

    llama-server -m embeddinggemma-300m.gguf --embeddings --port 8081      # the embedding model
    llama-server -m qwen3-4b.gguf --port 8082                                # the chat model (for Ask)
    familiar-eval run --system llama-server --embed-url http://127.0.0.1:8081 --chat-url http://127.0.0.1:8082

Search: text is split into pieces, embedded, and ranked by cosine against the embedded query; a file ranks by its best
piece. Ask: retrieve, then answer from the pieces with numbered citations, and rewrite follow-ups into stand-alone
questions first. It is a reference pipeline, deliberately plain, so a number from it measures the model, not clever
plumbing. Pictures, audio and video need a multimodal embedder and are reported as not supported."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

from .. import extract
from ..model import AskTrace, Hit
from .base import BaseSystem, Unsupported

# EmbeddingGemma's documented prompts. Another embedding model needs its own: --doc-prompt / --query-prompt.
DOC_PROMPT = "title: {title} | text: {text}"
QUERY_PROMPT = "task: search result | query: {text}"

ANSWER_SYSTEM = (
    "Answer the question using only the numbered passages. Cite the passages you use like [1] or [2]. "
    "If the passages do not contain the answer, reply exactly: I couldn't find that in your files."
)
REWRITE_SYSTEM = (
    "Rewrite the last question so it can be understood on its own, using the earlier conversation to fill in what it "
    "refers to. Reply with the rewritten question only."
)


class ServerError(RuntimeError):
    pass


def _post(url: str, body: dict, key: str | None, timeout: float) -> dict:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, json.dumps(body).encode(), headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise ServerError(f"{url}: HTTP {e.code} {e.read()[:200].decode('utf-8', 'replace')}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise ServerError(f"can't reach {url} ({e}). Is the server running? See `familiar-eval run --help`.") from None


def chunk(text: str, size: int = 900, overlap: int = 150) -> list[str]:
    text = " ".join(text.split())
    if len(text) <= size:
        return [text] if text else []
    out, i = [], 0
    while i < len(text):
        out.append(text[i:i + size])
        if i + size >= len(text):
            break
        i += size - overlap
    return out


class LlamaServer(BaseSystem):
    name = "llama-server"
    modalities = {"text", "pdf", "office"}

    def __init__(self, embed_url: str | None = None, chat_url: str | None = None, embed_model: str = "embedding",
                 chat_model: str = "chat", api_key: str | None = None, doc_prompt: str = DOC_PROMPT,
                 query_prompt: str = QUERY_PROMPT, top_k: int = 5, limit: int = 20, timeout: float = 120,
                 batch: int = 16, temperature: float = 0.0):
        self.embed_url = embed_url.rstrip("/") if embed_url else None
        self.chat_url = chat_url.rstrip("/") if chat_url else None
        self.embed_model, self.chat_model, self.api_key = embed_model, chat_model, api_key
        self.doc_prompt, self.query_prompt = doc_prompt, query_prompt
        self.top_k, self.limit, self.timeout, self.batch, self.temperature = top_k, limit, timeout, batch, temperature
        self.capabilities = ({"search"} if self.embed_url else set()) | ({"ask"} if self.chat_url and self.embed_url else set())
        self.meta: list[tuple[str, str, int | None, str]] = []   # path, kind, locator, text
        self.vectors = np.zeros((0, 1), np.float32)
        self.last_passages: list[tuple[str, str, int | None, str]] = []

    def describe(self) -> dict:
        return {"name": self.name, "embed_url": self.embed_url, "chat_url": self.chat_url,
                "embed_model": self.embed_model, "chat_model": self.chat_model, "doc_prompt": self.doc_prompt,
                "query_prompt": self.query_prompt, "top_k": self.top_k, "temperature": self.temperature}

    def _embed(self, texts: list[str]) -> np.ndarray:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch):
            r = _post(f"{self.embed_url}/v1/embeddings", {"model": self.embed_model, "input": texts[i:i + self.batch]},
                      self.api_key, self.timeout)
            data = sorted(r["data"], key=lambda d: d.get("index", 0))
            out.extend(d["embedding"] for d in data)
        v = np.asarray(out, np.float32)
        norms = np.linalg.norm(v, axis=1, keepdims=True)
        return v / np.where(norms == 0, 1, norms)

    def index(self, corpus: Path) -> None:
        if not self.embed_url:
            raise Unsupported("no --embed-url given")
        self.meta, texts = [], []
        for path, rel in extract.walk(corpus):
            for piece in extract.read(path):
                for part in chunk(piece.text):
                    self.meta.append((rel, piece.kind, piece.locator, part))
                    texts.append(self.doc_prompt.format(title=Path(rel).name, text=part))
        self.vectors = self._embed(texts) if texts else np.zeros((0, 1), np.float32)

    def _retrieve(self, query: str, limit: int) -> list[tuple[Hit, str]]:
        if not len(self.meta):
            return []
        q = self._embed([self.query_prompt.format(text=query)])[0]
        scores = self.vectors @ q
        best: dict[str, tuple[Hit, str]] = {}
        for i in np.argsort(-scores):
            path, kind, loc, text = self.meta[i]
            if path in best:
                continue
            best[path] = (Hit(path, float(scores[i]), kind, loc), text)
            if len(best) >= limit:
                break
        return list(best.values())

    def search(self, query: str) -> list[Hit]:
        return [h for h, _ in self._retrieve(query, self.limit)]

    def _chat(self, system: str, user: str) -> str:
        r = _post(f"{self.chat_url}/v1/chat/completions",
                  {"model": self.chat_model, "temperature": self.temperature,
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                  self.api_key, self.timeout)
        return r["choices"][0]["message"]["content"].strip()

    def ask(self, question: str, history: list[tuple[str, str]], conversation: str, index: int) -> AskTrace:
        if "ask" not in self.capabilities:
            raise Unsupported("Ask needs both --embed-url and --chat-url")
        started = time.time()
        standalone = question
        if history:
            convo = "\n".join(f"Q: {q}\nA: {a}" for q, a in history[-3:])
            standalone = self._chat(REWRITE_SYSTEM, f"{convo}\n\nLast question: {question}") or question
        found = self._retrieve(standalone, self.top_k)
        passages = "\n\n".join(f"[{i}] ({h.path}) {text}" for i, (h, text) in enumerate(found, 1))
        answer = self._chat(ANSWER_SYSTEM, f"Passages:\n{passages}\n\nQuestion: {standalone}")
        cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer) if 1 <= int(n) <= len(found)})
        return AskTrace(conversation=conversation, index=index, question=question, answer=answer,
                        cited_paths=[found[n - 1][0].path for n in cited], standalone=standalone,
                        unsupported_claim=not cited and "couldn't find" not in answer.lower(),   # an answer citing nothing
                        seconds=time.time() - started)
