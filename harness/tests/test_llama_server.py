"""The HTTP adapter against a fake OpenAI-style server: no model, but real requests, batching and parsing."""

import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from familiar_eval.cli import main
from familiar_eval.runner import run, score
from familiar_eval.systems.llama_server import LlamaServer, ServerError, chunk

DIM = 4096
IGNORE = {'the', 'a', 'an', 'of', 'to', 'and', 'or', 'in', 'is', 'it', 'for', 'on', 'with', 'if', 'then', 'task',
          'search', 'result', 'query', 'title', 'text'}      # common words and the prompt templates


def vec(text: str):
    """A bag-of-words embedding: texts that share words are close. Enough to test plumbing, not a model."""
    v = [0.0] * DIM
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in IGNORE:
            continue
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0
    return v


class Handler(BaseHTTPRequestHandler):
    log: list = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Handler.log.append((self.path, self.headers.get("Authorization"), body))
        if self.path == "/v1/embeddings":
            # Return out of order, as some servers do: the client must sort by index.
            data = [{"index": i, "embedding": vec(t)} for i, t in enumerate(body["input"])][::-1]
            out = {"data": data}
        else:
            user = body["messages"][-1]["content"]
            sys_msg = body["messages"][0]["content"]
            if sys_msg.startswith("Rewrite"):
                text = "Can I keep a pet in the apartment? deposit for the pet"
            elif "warranty" in user.lower() and "washing" in user.lower():
                text = "I couldn't find that in your files."
            else:
                m = re.search(r"\[1\] \(([^)]+)\)", user)
                text = f"See the deposit [1]. 15000 {m.group(1) if m else ''}"
            out = {"choices": [{"message": {"content": text}}]}
        raw = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture()
def server():
    Handler.log = []
    s = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def test_search_through_the_http_api(suite, server):
    sys_ = LlamaServer(embed_url=server, api_key="k", batch=4)
    sys_.index(suite.corpus)
    hits = sys_.search("refundable pet deposit for the cat or dog")
    assert hits[0].path == "docs/lease.docx"
    assert len({h.path for h in hits}) == len(hits)                 # a file appears once, by its best piece
    assert not any(h.path.startswith("traps/") for h in hits)
    embeds = [(p, a, b) for p, a, b in Handler.log if p == "/v1/embeddings"]
    assert all(a == "Bearer k" for _, a, _ in embeds)
    assert max(len(b["input"]) for _, _, b in embeds) <= 4          # batched
    assert any(t.startswith("title: lease.docx | text:") for _, _, b in embeds for t in b["input"])
    assert any(t.startswith("task: search result | query:") for _, _, b in embeds for t in b["input"])


def test_ask_rewrites_follow_ups_and_reports_cited_files(suite, server):
    s = LlamaServer(embed_url=server, chat_url=server)
    s.index(suite.corpus)
    first = s.ask("Can I keep a pet in my apartment?", [], "pet", 0)
    assert first.standalone == first.question and first.cited_paths and not first.unsupported_claim
    follow = s.ask("How much is the deposit for it?", [("Can I keep a pet?", "Yes")], "pet", 1)
    assert "pet" in follow.standalone and follow.standalone != follow.question
    none = s.ask("What is the warranty period on my washing machine?", [], "missing", 0)
    assert "couldn't find" in none.answer and none.cited_paths == []


def test_whole_run_through_the_adapter(suite, server):
    s = LlamaServer(embed_url=server, chat_url=server)
    scored = score(run(s, suite, "fake"), suite)
    assert scored.search and any(x.scored and x.reciprocal_rank == 1 for x in scored.search)
    assert any(a.correct for a in scored.ask)
    assert [a for a in scored.ask if a.conversation == "missing"][0].correct


def test_an_unreachable_server_says_how_to_fix_it(suite):
    s = LlamaServer(embed_url="http://127.0.0.1:9", timeout=1)
    with pytest.raises(ServerError, match="Is the server running"):
        s.index(suite.corpus)


def test_chunking_overlaps_and_covers_everything():
    text = "".join(f"w{i} " for i in range(600))
    parts = chunk(text, size=900, overlap=150)
    assert len(parts) > 1 and all(len(p) <= 900 for p in parts)
    assert parts[0][-150:] in parts[1]
    assert chunk("short") == ["short"] and chunk("   ") == []


def test_cli_runs_the_adapter(tmp_path, server, capsys):
    tb = str(tmp_path / "tb")
    main(["testbed", "build", tb])
    assert main(["run", tb, "--system", "llama-server", "--embed-url", server, "--chat-url", server,
                 "--out", str(tmp_path / "o"), "--label", "fake"]) == 0
    assert "Ask" in capsys.readouterr().out
