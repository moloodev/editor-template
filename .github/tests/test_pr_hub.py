"""Exercise the actual privileged workflow script with mocked GitHub API reads."""
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import textwrap
import unittest
from unittest.mock import patch


WORKFLOW = Path(__file__).resolve().parents[1] / "workflows/pr-hub.yml"
SCRIPT = textwrap.dedent(WORKFLOW.read_text().split("python3 <<'PY'\n", 1)[1].split("          PY\n", 1)[0])
API = "https://api.github.com"
REPO = "moloodev/editor-template"
PULL = f"{API}/repos/{REPO}/pulls/7"


class ForkEventTest(unittest.TestCase):
    def setUp(self):
        self.run = {
            "display_title": "pr-hub fork pull_request_review 7 42",
            "event": "pull_request_review",
            "head_repository": {"id": 2},
            "head_branch": "feature",
            "head_sha": "head",
            "pull_requests": [],
            "actor": {"id": 3},
        }
        self.pull = {
            "id": 70, "number": 7, "body": "API PR body", "merge_commit_sha": "merge",
            "base": {"repo": {"full_name": REPO}},
            "head": {"sha": "head", "ref": "feature", "repo": {"id": 2, "full_name": "fork/editor-template"}},
        }
        self.obj = {
            "id": 42, "pull_request_url": PULL, "state": "CHANGES_REQUESTED",
            "body": "API review body", "user": {"id": 3, "login": "reviewer"},
        }
        self.responses = {
            PULL: self.pull,
            f"{PULL}/reviews/42": self.obj,
            f"{API}/repos/{REPO}": {"id": 1, "full_name": REPO},
            f"{API}/orgs/moloodev": {"id": 4, "login": "moloodev"},
        }

    def execute(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            event = {"workflow_run": self.run, "organization": {"login": "moloodev"}}
            (root / "event.json").write_text(json.dumps(event))
            # An old, forged artifact must have no effect, even with matching IDs.
            artifact = root / "pr-hub-artifact"
            artifact.mkdir()
            (artifact / "event-name.txt").write_text(self.run["event"])
            (artifact / "event.json").write_text(json.dumps({
                "action": "submitted", "number": 7, "pull_request": self.pull,
                "repository": {"full_name": REPO}, "sender": {"id": 999},
                "review": {**self.obj, "state": "approved"},
            }))

            def get(request, timeout):
                self.assertEqual(timeout, 20)
                return io.BytesIO(json.dumps(self.responses[request.full_url]).encode())

            env = {
                "GITHUB_EVENT_PATH": str(root / "event.json"), "GITHUB_REPOSITORY": REPO,
                "GITHUB_API_URL": API, "GH_TOKEN": "test-only", "RUNNER_TEMP": directory,
                "GITHUB_OUTPUT": str(root / "output"),
            }
            with patch.dict(os.environ, env), patch("urllib.request.urlopen", get):
                try:
                    exec(compile(SCRIPT, str(WORKFLOW), "exec"), {})
                except ValueError:
                    self.assertFalse((root / "pr-hub-event.json").exists())
                    self.assertFalse((root / "output").exists())
                    raise
            self.assertIn(f"event_name={self.run['event']}\n", (root / "output").read_text())
            return json.loads((root / "pr-hub-event.json").read_text())

    def test_review_uses_only_api_fields(self):
        payload = self.execute()
        self.assertEqual(payload, {
            "action": "submitted", "number": 7, "pull_request": self.pull,
            "review": {**self.obj, "state": "changes_requested"},
            "sender": self.obj["user"], "repository": self.responses[f"{API}/repos/{REPO}"],
            "organization": self.responses[f"{API}/orgs/moloodev"],
        })

    def test_comment(self):
        self.run.update(event="pull_request_review_comment", display_title="pr-hub fork pull_request_review_comment 7 42")
        del self.obj["state"]
        self.responses[f"{API}/repos/{REPO}/pulls/comments/42"] = self.obj
        payload = self.execute()
        self.assertEqual(payload["action"], "created")
        self.assertEqual(payload["comment"], self.obj)
        self.assertEqual(payload["sender"], self.obj["user"])
        self.assertNotIn("review", payload)

    def test_merge_sha_and_populated_pr_metadata(self):
        self.run.update(head_sha="merge", pull_requests=[{"id": 70}])
        self.execute()

    def test_older_associated_sha_with_pagination(self):
        self.run["head_sha"] = "older"
        url = f"{API}/repos/{REPO}/commits/older/pulls?per_page=100&page="
        self.responses[url + "1"] = [{"id": 99}] * 100
        self.responses[url + "2"] = [{"id": 70}]
        self.execute()

    def test_reject_unrelated_sha(self):
        self.run["head_sha"] = "unrelated"
        self.responses[f"{API}/repos/{REPO}/commits/unrelated/pulls?per_page=100&page=1"] = [{"id": 99}]
        with self.assertRaisesRegex(ValueError, "SHA"):
            self.execute()

    def test_reject_forged_signal_metadata(self):
        for change in [
            {"event": "push"}, {"head_repository": {"id": 99}},
            {"head_branch": "other"}, {"pull_requests": [{"id": 99}]},
            {"actor": {"id": 99}}, {"display_title": "pr-hub fork pull_request_review 7 42 extra"},
        ]:
            with self.subTest(change=change):
                original = copy.deepcopy(self.run)
                self.run.update(change)
                with self.assertRaises(ValueError):
                    self.execute()
                self.run = original

    def test_reject_unrelated_api_objects(self):
        for obj, field, value in [
            (self.pull, "number", 8), (self.pull["base"]["repo"], "full_name", "other/repo"),
            (self.pull["head"]["repo"], "full_name", REPO),
            (self.obj, "id", 99), (self.obj, "pull_request_url", PULL + "8"),
        ]:
            with self.subTest(field=field, value=value):
                original = obj[field]
                obj[field] = value
                with self.assertRaises(ValueError):
                    self.execute()
                obj[field] = original
