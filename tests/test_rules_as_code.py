"""Reconciliation-as-code: rule unit cases, rule-change diff, change record, PR comment."""
import hashlib
import json
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from recon import cli, github, ruledemo, rulediff
from recon.ruletest import run_file

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ["healthcare", "fintech"])
def test_shipped_rule_cases_pass(name):
    _, results = run_file(ROOT / "rules" / f"{name}.cases.yaml")
    assert results and all(r.ok for r in results), [r for r in results if not r.ok]


def _cases(tmp_path, body):
    (tmp_path / "c.yaml").write_text((ROOT / "configs/healthcare.yaml").read_text())
    p = tmp_path / "t.yaml"
    p.write_text("config: c.yaml\nas_of: 2026-06-30\ndefaults: {party: A, item_code: X, date: 2026-03-02, group_key: g}\n"
                 "cases:\n" + body)
    return p


def test_failing_case_names_the_rule(tmp_path, capsys):
    p = _cases(tmp_path, '  - name: 5 dollars short is fine\n    expected: [{record_id: e1, amount: "80.00"}]\n'
                         '    actual: [{record_id: a1, amount: "75.00"}]\n    labels: {a1: within_tolerance}\n')
    _, [r] = run_file(p)
    assert not r.ok and r.problems == ["a1: expected within_tolerance, got underpayment"]
    with pytest.raises(SystemExit) as e:
        cli.main(["test-rules", str(p)])
    assert e.value.code == 1 and "0/1 rule cases pass" in capsys.readouterr().out


def test_float_money_and_unknown_labels_refused(tmp_path):
    with pytest.raises(ValueError, match="quoted string"):
        run_file(_cases(tmp_path, "  - name: f\n    expected: [{record_id: e1, amount: 80.5}]\n"))
    with pytest.raises(ValueError, match="unknown label"):
        run_file(_cases(tmp_path, '  - name: f\n    expected: [{record_id: e1, amount: "1.00"}]\n    labels: {e1: paid}\n'))


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    w = ruledemo.workspace()
    yield w, ruledemo.run(verbose=False, w=w)
    shutil.rmtree(w)


def test_rule_change_demo_scorecard(demo):
    _, r = demo
    assert r["correct"] == r["changes"] == 5, r["results"]
    widen = r["results"][0]
    assert any("recall drops" in x for x in widen["reasons"])
    assert any(x.startswith("clears ") for x in widen["reasons"])
    co = r["results"][1]
    assert any("denial → short_pay" in x for x in co["reasons"])
    assert r["results"][4]["records_changed"] == 0 and r["results"][4]["reasons"] == []


def test_change_record_is_hashed_and_complete(demo):
    w, _ = demo
    rec = json.loads((w / "out/pr1/change_record.json").read_text())
    claimed = rec.pop("record_sha256")
    assert hashlib.sha256(json.dumps(rec, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == claimed
    assert rec["base"]["config_sha256"] != rec["head"]["config_sha256"]
    assert rec["inputs_sha256"] and rec["verdict"] == "block" and rec["approved_by"] is None
    # both runs read the same stored inputs
    b = json.loads((w / "out/pr1/base/summary.json").read_text())["inputs"]
    h = json.loads((w / "out/pr1/head/summary.json").read_text())["inputs"]
    assert {k: v["sha256"] for k, v in b.items()} == {k: v["sha256"] for k, v in h.items()}


def test_markdown_comment(demo):
    w, _ = demo
    rec = json.loads((w / "out/pr1/change_record.json").read_text())
    md = rulediff.markdown(rec)
    assert md.startswith(rulediff.MARKER) and "BLOCK" in md and "Largest breaks this change would hide" in md


def test_base_config_from_git_ref(tmp_path):
    run = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)
    run("init", "-q")
    run("config", "user.email", "t@example.test")
    run("config", "user.name", "t")
    (tmp_path / "configs").mkdir()
    cfg = tmp_path / "configs" / "x.yaml"
    cfg.write_text("industry: old\n")
    run("add", ".")
    run("commit", "-qm", "base")
    cfg.write_text("industry: new\n")
    assert rulediff.config_at_ref(cfg, "HEAD") == "industry: old\n"


class FakeGitHub(BaseHTTPRequestHandler):
    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        return json.loads(self.rfile.read(int(self.headers["Content-Length"])))

    def do_GET(self):
        self._send(200, self.server.comments if "page=1" in self.path else [])

    def do_POST(self):
        self.server.comments.append({"id": 9, "body": self._body()["body"]})
        self._send(201, {"id": 9})

    def do_PATCH(self):
        self.server.patched.append((self.path, self._body()))
        self._send(200, {})

    def log_message(self, *a):
        pass


def test_sticky_comment():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
    srv.comments, srv.patched = [{"id": 1, "body": "looks good"}], []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    api = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert github.upsert_comment("<!-- m --> v1", "<!-- m -->", "o/r", 3, "t", api) == ("created", 9)
        assert github.upsert_comment("<!-- m --> v2", "<!-- m -->", "o/r", 3, "t", api) == ("updated", 9)
        assert srv.patched == [("/repos/o/r/issues/comments/9", {"body": "<!-- m --> v2"})]
    finally:
        srv.shutdown()
