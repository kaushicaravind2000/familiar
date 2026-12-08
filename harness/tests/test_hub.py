"""`fetch` against a fake Hugging Face Hub: real HTTP, redirects, a lock, and the ways it must refuse."""

import gzip
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from familiar_eval.cases import CaseError
from familiar_eval.cli import main
from familiar_eval.hub import Hub, LOCK, fetch, safe_relative
from familiar_eval.suites import build_beir

COMMIT = "a" * 40
COMMIT2 = "b" * 40

DOCS = [{"_id": f"d{i}", "title": f"T{i}", "text": f"document {i} about topic{i % 4}"} for i in range(40)]
QUERIES = [{"_id": f"q{i}", "text": f"topic{i % 4} document {i}"} for i in range(8)]
QRELS = "query-id\tcorpus-id\tscore\n" + "".join(f"q{i}\td{i}\t1\n" for i in range(8))


def jl(rows):
    return "\n".join(json.dumps(r) for r in rows).encode()


class State:
    token_seen: dict = {}
    files = {
        "BeIR/mini": {"corpus.jsonl.gz": gzip.compress(jl(DOCS)), "queries.jsonl": jl(QUERIES), ".gitattributes": b"x",
                      "README.md": b"card"},
        "BeIR/mini-qrels": {"test.tsv": QRELS.encode()},
        "evil/repo": {"../../escape.txt": b"nope"},
        "big/repo": {"huge.bin": b"x" * 5000},
    }
    licenses = {"BeIR/mini": "cc-by-sa-4.0", "BeIR/mini-qrels": "cc-by-sa-4.0"}
    head = COMMIT


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path
        State.token_seen[path] = (self.headers.get("Authorization"), self.headers.get("Host"))
        if path.startswith("/api/datasets/"):
            repo, _, rev = path[len("/api/datasets/"):].partition("/revision/")
            if repo not in State.files:
                return self._send(404)
            if repo == "gated/x":
                return self._send(401)
            sha = State.head if rev == "main" else (rev if len(rev) == 40 else "0" * 40)
            card = {"license": State.licenses[repo]} if repo in State.licenses else {}
            body = json.dumps({"sha": sha, "cardData": card,
                               "siblings": [{"rfilename": n} for n in State.files[repo]]}).encode()
            return self._send(200, body, {"Content-Type": "application/json"})
        if path.startswith("/datasets/"):
            repo = "/".join(path[len("/datasets/"):].split("/")[:2])
            name = path.split("/resolve/")[1].split("/", 1)[1]
            name = name.replace("%2E", ".").replace("%2F", "/")
            if repo not in State.files or name not in State.files[repo]:
                return self._send(404)
            if self.headers.get("X-Redirect-Test") is None and name.endswith("queries.jsonl"):
                # The real Hub redirects to a storage host: the same address spelled differently, so the host differs.
                host = self.headers["Host"].replace("127.0.0.1", "localhost")
                return self._send(302, headers={"Location": f"http://{host}/cdn/{repo}/{name}"})
            return self._send(200, State.files[repo][name])
        if path.startswith("/cdn/"):
            repo = "/".join(path[len("/cdn/"):].split("/")[:2])
            name = path[len("/cdn/" + repo + "/"):]
            return self._send(200, State.files[repo][name])
        self._send(404)


@pytest.fixture()
def server():
    State.token_seen = {}
    State.head = COMMIT
    s = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def test_fetch_pins_the_commit_and_locks_every_file(tmp_path, server):
    lock = fetch(["BeIR/mini", "BeIR/mini-qrels"], tmp_path, Hub(server))
    assert lock["BeIR/mini"]["revision"] == COMMIT and lock["BeIR/mini"]["license"] == "cc-by-sa-4.0"
    files = lock["BeIR/mini"]["files"]
    assert set(files) == {"corpus.jsonl.gz", "queries.jsonl"}              # not .gitattributes, not the README card
    assert files["queries.jsonl"] == hashlib.sha256(jl(QUERIES)).hexdigest()
    assert (tmp_path / "BeIR__mini/corpus.jsonl.gz").exists() and (tmp_path / LOCK).exists()
    assert not list(tmp_path.rglob("*.part"))


def test_fetching_again_uses_the_locked_commit_even_if_main_moved(tmp_path, server):
    fetch(["BeIR/mini-qrels"], tmp_path, Hub(server))
    State.head = COMMIT2
    lock = fetch(["BeIR/mini-qrels"], tmp_path, Hub(server))
    assert lock["BeIR/mini-qrels"]["revision"] == COMMIT                    # the lock wins
    assert fetch(["BeIR/mini-qrels"], tmp_path, Hub(server), update=True)["BeIR/mini-qrels"]["revision"] == COMMIT2


def test_changed_bytes_at_the_same_commit_are_refused(tmp_path, server):
    fetch(["BeIR/mini-qrels"], tmp_path, Hub(server))
    State.files["BeIR/mini-qrels"]["test.tsv"] = b"query-id\tcorpus-id\tscore\nq0\tdX\t1\n"
    try:
        with pytest.raises(CaseError, match="differs from the lock"):
            fetch(["BeIR/mini-qrels"], tmp_path, Hub(server))
    finally:
        State.files["BeIR/mini-qrels"]["test.tsv"] = QRELS.encode()


def test_the_token_goes_to_the_hub_and_not_to_the_storage_host(tmp_path, server):
    fetch(["BeIR/mini"], tmp_path, Hub(server, token="secret"))
    api = [v for k, v in State.token_seen.items() if k.startswith("/api/")]
    cdn = [v for k, v in State.token_seen.items() if k.startswith("/cdn/")]
    assert api and all(a == "Bearer secret" for a, _ in api)
    assert cdn and all(a is None for a, _ in cdn)                         # dropped on the redirect to another host


def test_a_hostile_file_name_cannot_leave_the_folder(tmp_path, server):
    with pytest.raises(CaseError, match="would leave the output folder"):
        fetch(["evil/repo"], tmp_path / "out", Hub(server), include=["*"])
    assert not (tmp_path / "escape.txt").exists()
    for bad in ("/etc/passwd", "a/../../b", "..", "x\x00y"):
        with pytest.raises(CaseError):
            safe_relative(bad)
    assert str(safe_relative("sub/ok.txt")) == "sub/ok.txt"


def test_size_cap_gated_and_missing_datasets_and_bad_names(tmp_path, server):
    with pytest.raises(CaseError, match="over the 0 MB limit|limit"):
        fetch(["big/repo"], tmp_path, Hub(server), max_mb=0)
    assert not list(tmp_path.rglob("huge.bin*"))                          # no half file left behind
    with pytest.raises(CaseError, match="not found"):
        fetch(["nobody/nothing"], tmp_path, Hub(server))
    with pytest.raises(CaseError, match="not a dataset name"):
        fetch(["../../etc"], tmp_path, Hub(server))
    with pytest.raises(CaseError, match="can't reach"):
        fetch(["BeIR/mini"], tmp_path, Hub("http://127.0.0.1:9", timeout=1))
    with pytest.raises(CaseError, match="one dataset at a time"):
        fetch(["a/b", "c/d"], tmp_path, Hub(server), revision=COMMIT)


def test_the_licence_is_shown_first_and_declining_downloads_nothing(tmp_path, server):
    shown = []
    with pytest.raises(CaseError, match="not downloaded"):
        fetch(["BeIR/mini"], tmp_path, Hub(server), progress=shown.append, confirm=lambda q: False)
    assert any("cc-by-sa-4.0" in s for s in shown)
    assert not list(tmp_path.rglob("*.jsonl*"))


def test_fetch_to_testbed_to_run_end_to_end(tmp_path, server, monkeypatch, capsys):
    monkeypatch.setenv("HF_ENDPOINT", server)
    out = str(tmp_path / "data")
    assert main(["fetch", "BeIR/mini", "BeIR/mini-qrels", "--out", out, "--yes"]) == 0
    assert "licence cc-by-sa-4.0" in capsys.readouterr().out
    suite = build_beir(out, tmp_path / "tb", max_docs=25, max_queries=6)      # gz corpus, repos in their own folders
    assert len(suite.search) == 6 and "source_lock" in suite.params
    assert main(["run", str(tmp_path / "tb"), "--system", "bm25", "--out", str(tmp_path / "r")]) == 0
    assert "beir" in capsys.readouterr().out
