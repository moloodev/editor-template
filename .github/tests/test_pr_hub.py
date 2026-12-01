"""Exercise the actual privileged workflow script with mocked GitHub API reads."""
import copy
import hashlib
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
SIGNAL_PATH = ".github/workflows/pr-hub-fork-signal.yml"
SIGNAL = WORKFLOW.with_name("pr-hub-fork-signal.yml").read_bytes()


def blob_id(content):
    return hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()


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
            "created_at": "2026-12-01T03:00:05Z",
            "run_attempt": 1,
            "path": SIGNAL_PATH,
        }
        self.pull = {
            "id": 70, "number": 7, "body": "API PR body", "merge_commit_sha": "merge",
            "base": {"repo": {"full_name": REPO}},
            "head": {"sha": "head", "ref": "feature", "repo": {"id": 2, "full_name": "fork/editor-template"}},
        }
        self.obj = {
            "id": 42, "pull_request_url": PULL, "state": "CHANGES_REQUESTED",
            "body": "API review body", "user": {"id": 3, "login": "reviewer"},
            "submitted_at": "2026-12-01T03:00:00Z",
        }
        self.objects = [self.obj]
        self.source = {"sha": blob_id(SIGNAL)}
        self.responses = {
            PULL: self.pull,
            f"{PULL}/reviews?per_page=100&page=1": self.objects,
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
                if request.full_url == f"{API}/repos/{REPO}/contents/{SIGNAL_PATH}?ref={self.run['head_sha']}":
                    return io.BytesIO(json.dumps(self.source).encode())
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

    def use_comment(self):
        self.run.update(event="pull_request_review_comment", display_title="pr-hub fork pull_request_review_comment 7 42")
        del self.obj["state"]
        self.obj["created_at"] = self.obj.pop("submitted_at")
        self.obj["updated_at"] = self.obj["created_at"]
        self.responses[f"{PULL}/comments?per_page=100&page=1"] = self.objects

    def add_object(self, object_id, stamp, actor=3):
        obj = {**self.obj, "id": object_id, "user": {"id": actor}}
        obj["submitted_at" if "submitted_at" in obj else "created_at"] = stamp
        self.objects.append(obj)
        return obj

    def test_comment(self):
        self.use_comment()
        payload = self.execute()
        self.assertEqual(payload["action"], "created")
        self.assertEqual(payload["comment"], self.obj)
        self.assertEqual(payload["sender"], self.obj["user"])
        self.assertNotIn("review", payload)

    def test_reject_reused_older_review_id_by_same_author(self):
        older = self.add_object(41, "2026-11-30T03:00:00Z")
        older["state"] = "APPROVED"
        self.run["display_title"] = "pr-hub fork pull_request_review 7 41"
        with self.assertRaisesRegex(ValueError, "API-selected"):
            self.execute()

    def test_bound_object_comes_from_api_actor_and_run_time(self):
        for comment in [False, True]:
            with self.subTest(comment=comment):
                self.setUp()
                if comment:
                    self.use_comment()
                self.add_object(41, "2026-11-30T03:00:00Z")
                self.add_object(43, "2026-12-01T03:00:04Z", actor=99)
                self.add_object(44, "2026-12-01T03:00:06Z")  # Arrived after the run.
                self.objects.reverse()  # Do not rely on API ordering.
                payload = self.execute()
                obj = payload["comment" if comment else "review"]
                self.assertEqual(obj["id"], 42)
                self.assertEqual(obj["body"], "API review body")
                if not comment:
                    self.assertEqual(obj["state"], "changes_requested")

    def test_reject_outside_creation_window(self):
        for created_at in ["2026-12-01T03:00:31Z", "2026-12-01T02:59:59Z"]:
            with self.subTest(created_at=created_at):
                self.run["created_at"] = created_at
                with self.assertRaisesRegex(ValueError, "No unique"):
                    self.execute()

    def test_creation_window_boundaries(self):
        for created_at in ["2026-12-01T03:00:00Z", "2026-12-01T03:00:30Z"]:
            with self.subTest(created_at=created_at):
                self.run["created_at"] = created_at
                self.execute()

    def test_reject_ambiguous_nearby_submissions(self):
        self.add_object(43, "2026-12-01T03:00:04Z")
        with self.assertRaisesRegex(ValueError, "No unique"):
            self.execute()

    def test_reject_non_create_triggers_even_with_forged_create_title(self):
        for comment, before, after in [
            (False, b"[submitted]", b"[submitted, edited]"),
            (False, b"[submitted]", b"[submitted, dismissed]"),
            (True, b"[created]", b"[created, edited]"),
            (True, b"[created]", b"[created, deleted]"),
            (False, b"types: [submitted]", b""),  # Default: all actions.
        ]:
            with self.subTest(comment=comment, after=after):
                self.setUp()
                if comment:
                    self.use_comment()
                # Even a fresh, actor-matching object cannot hide an edit/delete
                # signal behind the normal title. The run's source proves types.
                self.source["sha"] = blob_id(SIGNAL.replace(before, after))
                with self.assertRaisesRegex(ValueError, "action cannot be proven"):
                    self.execute()

    def test_reject_modified_signal_title_expression(self):
        self.source["sha"] = blob_id(SIGNAL.replace(b"github.event.review.id", b"41"))
        with self.assertRaisesRegex(ValueError, "action cannot be proven"):
            self.execute()

    def test_pending_review_is_not_submission(self):
        self.obj["submitted_at"] = None
        with self.assertRaisesRegex(ValueError, "No unique"):
            self.execute()

    def test_reject_same_second_dismissal(self):
        self.obj["state"] = "DISMISSED"
        with self.assertRaisesRegex(ValueError, "Non-submitted"):
            self.execute()

    def test_object_listing_pagination(self):
        for object_id in range(100, 200):
            self.add_object(object_id, "2026-11-30T03:00:00Z")
        self.responses[f"{PULL}/reviews?per_page=100&page=1"] = self.objects[1:]
        self.responses[f"{PULL}/reviews?per_page=100&page=2"] = [self.obj]
        self.assertEqual(self.execute()["review"]["id"], 42)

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
            {"run_attempt": 2},
            {"path": ".github/workflows/other.yml"},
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
