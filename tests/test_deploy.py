"""验证下载归档与部署记录指向同一提交。"""

import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import deploy


class DeployRefTest(unittest.TestCase):
    def test_old_official_state_moves_to_new_repo_and_keeps_version(self):
        state = {"repo": "https://github.com/zijiren233/ok-Onmyoji.git", "ref_type": "tag",
                 "ref": "v1.5.0", "commit": "abc", "updated_at": "yesterday", "extra": 7}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, deploy.STATE_FILE)
            for old_repo in ("zijiren233/ok-Onmyoji", state["repo"]):
                with self.subTest(repo=old_repo):
                    path.write_text(json.dumps({**state, "repo": old_repo}), encoding="utf-8")
                    loaded = deploy.load_state(folder)
                    self.assertEqual((loaded["repo"], loaded["ref"], loaded["commit"]),
                                     ("zijiren233/ok-Onmyoji-pro", "v1.5.0", "abc"))
                    self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                                     {**state, "repo": "zijiren233/ok-Onmyoji-pro"})

            fork = {**state, "repo": "player/ok-Onmyoji"}
            path.write_text(json.dumps(fork), encoding="utf-8")
            with patch.object(deploy, "_save_state") as save:
                self.assertEqual(deploy.load_state(folder)["repo"], "player/ok-Onmyoji")
                save.assert_not_called()

    def test_launcher_migrates_only_exact_upstream_in_its_own_install(self):
        old_url = "https://github.com/zijiren233/ok-Onmyoji.git"
        fork = {"name": "Custom", "git_url": "https://github.com/player/ok-Onmyoji.git"}
        app = {"name": "ok-Onmyoji", "current_profile": "Custom", "profiles": [
            {"name": "China", "git_url": old_url, "pip_args": "--quiet"}, fork]}
        with tempfile.TemporaryDirectory() as folder:
            working = Path(folder, "data", "apps", "ok-Onmyoji", "working")
            working.mkdir(parents=True)
            path = working.parent / "app.json"
            for invalid in ({"name": "other", "profiles": app["profiles"]}, {"name": "ok-Onmyoji", "profiles": {}}):
                path.write_text(json.dumps(invalid), encoding="utf-8")
                with patch.object(deploy, "_write_json") as write:
                    deploy.migrate_launcher_repo(working)
                    write.assert_not_called()
            path.write_text(json.dumps(app), encoding="utf-8")
            with patch.object(deploy, "_write_json") as write:
                deploy.migrate_launcher_repo(working.parent / "source")
                write.assert_not_called()
            deploy.migrate_launcher_repo(working)
            app["profiles"][0]["git_url"] = "https://github.com/zijiren233/ok-Onmyoji-pro.git"
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), app)
            with patch.object(deploy, "_write_json") as write:
                deploy.migrate_launcher_repo(working)
                write.assert_not_called()

    def test_invalid_state_can_be_reopened(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / deploy.STATE_FILE
            default = deploy.load_state(folder)
            for data in (None, [], {}, {"repo": 3, "ref": "main"},
                         {"repo": "owner/project", "ref": "main", "ref_type": []}):
                with self.subTest(data=data):
                    path.write_text(json.dumps(data), encoding="utf-8")
                    self.assertEqual(deploy.load_state(folder), default)
            path.write_text('{"repo":"owner/project","ref":"stable","commit":42}', encoding="utf-8")
            recovered = deploy.load_state(folder)
            self.assertEqual((recovered["repo"], recovered["ref"], recovered["ref_type"], recovered["commit"]),
                             ("owner/project", "stable", "branch", ""))

    def test_branch_with_hash_keeps_its_full_archive_path(self):
        self.assertEqual(deploy._archive_url("owner/project", "branch", "fix/issue#7"),
                         "https://github.com/owner/project/archive/refs/heads/fix/issue%237.zip")

    def _deploy_branch(self, sha):
        archive = io.BytesIO()
        with ZipFile(archive, "w") as output:
            output.writestr("source/main.py", "# new version\n")
            output.writestr("source/configs/settings.json", "archive")
        archive.seek(0)
        opener = Mock()
        opener.open.return_value = archive

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / "configs" / "settings.json"
            config.parent.mkdir()
            config.write_text("local", encoding="utf-8")
            deploy._save_state(root, {"commit": "previous"})
            with (patch.object(deploy, "get_remote_commit", return_value=sha) as resolve,
                  patch.object(deploy, "_build_opener", return_value=opener),
                  patch("builtins.print")):
                self.assertTrue(deploy.deploy_ref(root, "owner/project", "branch", "full-fixed"))
            self.assertEqual(resolve.call_args.args, ("owner/project", "refs/heads/full-fixed"))
            self.assertEqual(config.read_text(encoding="utf-8"), "local")
            self.assertTrue((root / "main.py").is_file())
            self.assertEqual(deploy.load_state(root)["commit"], sha)
        return opener.open.call_args.args[0]

    def test_resolved_branch_downloads_commit_archive(self):
        sha = "123abc" * 6 + "1234"
        self.assertEqual(self._deploy_branch(sha), f"https://github.com/owner/project/archive/{sha}.zip")

    def test_unresolved_branch_does_not_record_previous_sha(self):
        url = self._deploy_branch("")
        self.assertEqual(url, "https://github.com/owner/project/archive/refs/heads/full-fixed.zip")

    def test_auto_update_distinguishes_unreachable_remote_from_same_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            state = {"repo": "owner/project", "ref_type": "tag", "ref": "stable", "commit": "abc"}
            deploy._save_state(folder, state)
            with patch.object(deploy, "get_remote_commit", side_effect=["", "abc"]) as remote:
                self.assertIsNone(deploy.deploy_ref(folder, "owner/project", "tag", "stable", force=False))
                self.assertIs(deploy.deploy_ref(folder, "owner/project", "tag", "stable", force=False), False)
                self.assertEqual(remote.call_args.args[1], "refs/tags/stable")

    def test_locked_stale_template_leaves_deployment_unverified_until_retry(self):
        def archive():
            output = io.BytesIO()
            with ZipFile(output, 'w') as zf:
                zf.writestr('source/assets/templates/new.png', b'new')
            output.seek(0)
            return output

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            old = root / 'assets/templates/old.png'
            old.parent.mkdir(parents=True)
            old.write_bytes(b'old')
            deploy._save_state(root, {"repo": "owner/project", "ref_type": "branch", "ref": "main", "commit": "old"})
            opener = Mock()
            opener.open.side_effect = lambda *_, **__: archive()
            with (patch.object(deploy, "resolve_ref", side_effect=["new", "old"]),
                  patch.object(deploy, "_build_opener", return_value=opener),
                  patch("builtins.print")):
                with patch.object(deploy.os, "remove", side_effect=PermissionError("locked")), self.assertRaises(OSError):
                    deploy.deploy_ref(root, "owner/project", "branch", "main", force=False)
                self.assertEqual(deploy.load_state(root)['commit'], '')
                self.assertTrue(deploy.deploy_ref(root, "owner/project", "branch", "main", force=False))
                self.assertFalse(old.exists())
                self.assertEqual(deploy.load_state(root)['commit'], 'old')
