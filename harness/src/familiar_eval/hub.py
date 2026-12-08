"""Downloading datasets from the Hugging Face Hub, reproducibly, with the standard library only.

    familiar-eval fetch BeIR/scifact BeIR/scifact-qrels --out data/scifact
    familiar-eval from-beir data/scifact testbed-scifact

What it guarantees:
* **A pinned commit.** A branch name is resolved to the commit it points at, and that commit is what is downloaded.
* **A lock file** (`fetch.lock.json` in the output folder) records the commit and a SHA-256 for every file. Fetching again
  uses the locked commit and fails if any file's hash differs, so two people get the same bytes or an error, never a
  silent difference. `--update` re-resolves.
* **The licence is shown before anything is downloaded.** Datasets have their own licences; the harness stores none.
* **Your token goes only to the Hub.** `HF_TOKEN` (for gated datasets) is sent to the Hub host, and dropped when the Hub
  redirects a download to its storage servers.
* **Nothing is written outside the output folder**, whatever file names the server lists, and each file is size-capped.

`HF_ENDPOINT` changes the Hub address (a mirror, or a test server), as in Hugging Face's own tools. The Hub API used is
the public one (`/api/datasets/<repo>/revision/<rev>` and `/datasets/<repo>/resolve/<commit>/<file>`)."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .cases import CaseError

DEFAULT_ENDPOINT = "https://huggingface.co"
LOCK = "fetch.lock.json"
DEFAULT_MAX_MB = 2048
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)?$")
_SHA = re.compile(r"^[0-9a-f]{40}$")


class _StripAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    """The Hub redirects downloads to other hosts; the token must not follow it there."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlparse(newurl).netloc != urllib.parse.urlparse(req.full_url).netloc:
            new.headers.pop("Authorization", None)
            new.unredirected_hdrs.pop("Authorization", None)
        return new


@dataclass
class DatasetInfo:
    repo: str
    revision: str            # the commit
    files: list[str]
    license: str | None


class Hub:
    def __init__(self, endpoint: str | None = None, token: str | None = None, timeout: float = 60):
        self.endpoint = (endpoint or os.environ.get("HF_ENDPOINT") or DEFAULT_ENDPOINT).rstrip("/")
        self.token = token if token is not None else os.environ.get("HF_TOKEN")
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_StripAuthOnRedirect)

    def _open(self, url: str):
        req = urllib.request.Request(url, headers={"User-Agent": "familiar-eval"})
        if self.token and url.startswith(self.endpoint):
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            return self._opener.open(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise CaseError(f"{url}: HTTP {e.code}. A gated or private dataset needs you to accept its terms on the "
                                "Hub and set HF_TOKEN.") from None
            if e.code == 404:
                raise CaseError(f"{url}: not found. Check the dataset name and revision.") from None
            raise CaseError(f"{url}: HTTP {e.code}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise CaseError(f"can't reach {self.endpoint} ({e}). Check your connection, a proxy (HTTPS_PROXY), or "
                            "HF_ENDPOINT.") from None

    def info(self, repo: str, revision: str = "main") -> DatasetInfo:
        if not _REPO.match(repo):
            raise CaseError(f"{repo!r} is not a dataset name like 'BeIR/scifact'")
        with self._open(f"{self.endpoint}/api/datasets/{repo}/revision/{urllib.parse.quote(revision, safe='')}") as r:
            d = json.loads(r.read())
        sha = d.get("sha")
        if not isinstance(sha, str) or not _SHA.match(sha):
            raise CaseError(f"{repo}: the Hub did not return a commit hash, so the download can't be pinned")
        card = d.get("cardData") or {}
        lic = card.get("license")
        return DatasetInfo(repo, sha, sorted(s["rfilename"] for s in d.get("siblings", []) if "rfilename" in s),
                           ", ".join(lic) if isinstance(lic, list) else lic)

    def download(self, repo: str, commit: str, name: str, dest: Path, max_bytes: int) -> str:
        """Write one file and return its SHA-256. Written to a .part file first, so a failure leaves no half file."""
        url = f"{self.endpoint}/datasets/{repo}/resolve/{commit}/{urllib.parse.quote(name)}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        h, size = hashlib.sha256(), 0
        try:
            with self._open(url) as r, open(part, "wb") as f:
                length = r.headers.get("Content-Length")
                if length and int(length) > max_bytes:
                    raise CaseError(f"{name}: {int(length) / 2**20:.0f} MB is over the {max_bytes // 2**20} MB limit "
                                    "(--max-mb raises it, --include picks other files)")
                for block in iter(lambda: r.read(1 << 20), b""):
                    size += len(block)
                    if size > max_bytes:
                        raise CaseError(f"{name}: over the {max_bytes // 2**20} MB limit (--max-mb raises it)")
                    h.update(block)
                    f.write(block)
            part.replace(dest)
        finally:
            part.unlink(missing_ok=True)
        return h.hexdigest()


def safe_relative(name: str) -> Path:
    """A file name from the server, refused unless it stays inside the output folder."""
    p = Path(name)
    if p.is_absolute() or ".." in p.parts or name.startswith(("/", "\\")) or "\x00" in name:
        raise CaseError(f"refusing file name {name!r} from the server: it would leave the output folder")
    return p


def fetch(repos: list[str], out: str | Path, hub: Hub | None = None, revision: str | None = None,
          include: list[str] | None = None, max_mb: int = DEFAULT_MAX_MB, update: bool = False,
          progress: Callable[[str], None] = lambda s: None, confirm: Callable[[str], bool] | None = None) -> dict:
    """Download each dataset into <out>/<name>/ and write the lock. Returns the lock."""
    if revision and len(repos) != 1:
        raise CaseError("--revision applies to one dataset at a time")
    hub = hub or Hub()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    lock_path = out / LOCK
    lock = json.loads(lock_path.read_text()) if lock_path.exists() else {}
    for repo in repos:
        locked = lock.get(repo)
        pinned = revision or (locked["revision"] if locked and not update else "main")
        info = hub.info(repo, pinned)
        progress(f"{repo}: commit {info.revision[:12]}, licence: {info.license or 'not stated on the Hub'}")
        if confirm and not confirm(f"{repo} is licensed '{info.license or 'unknown'}'. Download?"):
            raise CaseError(f"{repo}: not downloaded")
        names = [n for n in info.files if not include or any(fnmatch.fnmatch(n, pat) for pat in include)]
        names = [n for n in names if n not in (".gitattributes",) and not n.endswith(".md")] if not include else names
        if not names:
            raise CaseError(f"{repo}: no files to download (it lists {len(info.files)}; --include was "
                            f"{include or 'not given'}). Files: {', '.join(info.files[:8])}")
        want = locked["files"] if locked and locked["revision"] == info.revision and not update else {}
        folder = out / repo.replace("/", "__")
        files: dict[str, str] = {}
        for n in names:
            dest = folder / safe_relative(n)
            progress(f"  downloading {repo}/{n}")
            digest = hub.download(repo, info.revision, n, dest, max_mb * 2**20)
            if n in want and want[n] != digest:
                dest.unlink(missing_ok=True)
                raise CaseError(f"{repo}/{n}: its hash differs from the lock ({digest[:12]} against {want[n][:12]}). "
                                "The data changed since it was locked; use --update to accept the new data.")
            files[n] = digest
        lock[repo] = {"revision": info.revision, "license": info.license, "files": files}
    lock_path.write_text(json.dumps(lock, indent=1, sort_keys=True))
    return lock
