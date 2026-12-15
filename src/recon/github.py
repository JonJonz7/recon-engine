"""Post one pull-request comment and update it in place on later pushes (standard library only)."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


class GitHubError(RuntimeError):
    pass


def _call(method, url, token, body=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token.strip()}",
                                          "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28",
                                          "Content-Type": "application/json", "User-Agent": "recon-diff"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raise GitHubError(f"GitHub {method} {url} -> HTTP {e.code}") from None


def pr_from_env():
    repo, event = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_EVENT_PATH")
    if not repo or not event:
        raise GitHubError("not running in GitHub Actions")
    with open(event, encoding="utf-8") as f:
        data = json.load(f)
    number = (data.get("pull_request") or {}).get("number") or data.get("number")
    if not number:
        raise GitHubError("this workflow run isn't for a pull request")
    return repo, int(number)


def upsert_comment(body, marker, repo, number, token, api=None):
    api = (api or os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
    for page in range(1, 11):
        comments = _call("GET", f"{api}/repos/{repo}/issues/{number}/comments?per_page=100&page={page}", token)
        for c in comments or []:
            if marker in (c.get("body") or ""):
                _call("PATCH", f"{api}/repos/{repo}/issues/comments/{c['id']}", token, {"body": body})
                return "updated", c["id"]
        if not comments or len(comments) < 100:
            break
    c = _call("POST", f"{api}/repos/{repo}/issues/{number}/comments", token, {"body": body})
    return "created", c["id"]
