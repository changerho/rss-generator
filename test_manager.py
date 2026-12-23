import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manager_core import detect, validate_all, validate_source, git, sync_sources

CFG = {"id":"example","name":"Example","url":"https://example.org/","selector":{"css":"h2 a"},
       "limit":50,"minimum_items":2,"min_title_length":4}
HTML = b"""<html><main><article><h2><a href="/one/">First public article</a></h2><time datetime="2025-01-01">Date</time></article><article><h2><a href="/two/">Second public article</a></h2></article></main><footer><a href="/about/">About this site</a></footer></html>"""

class ManagerTests(unittest.TestCase):
    def test_suggestions(self):
        results=detect(HTML, CFG["url"], CFG)
        self.assertTrue(results)
        self.assertEqual(len(results[0]["items"]),2)
        self.assertEqual(results[0]["items"][0]["link"],"https://example.org/one/")
    def test_validation(self):
        validate_all([CFG])
        with self.assertRaises(ValueError):validate_all([CFG,CFG])
        with self.assertRaises(ValueError):validate_source(dict(CFG,url="http://localhost/"))
        with self.assertRaises(ValueError):validate_source(dict(CFG,id="../bad"))
        with self.assertRaises(ValueError):validate_source(dict(CFG,limit=0))
    def test_local_git_sync_conflict(self):
        env={"GIT_AUTHOR_NAME":"RSS Test","GIT_AUTHOR_EMAIL":"test@example.org",
             "GIT_COMMITTER_NAME":"RSS Test","GIT_COMMITTER_EMAIL":"test@example.org"}
        with patch.dict(os.environ, env), tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            origin=root/"origin.git";seed=root/"seed"
            git(root,"init","--bare","--initial-branch=main",str(origin))
            git(root,"clone",str(origin),str(seed))
            (seed/"sources.json").write_text(json.dumps([CFG]),encoding="utf-8")
            git(seed,"add","sources.json");git(seed,"commit","-m","seed");git(seed,"push","origin","HEAD:main")
            modified=[dict(CFG,name="New name")]
            self.assertIn("同步成功",sync_sources(modified,[CFG],repo=str(origin)))
            self.assertIn("一致",sync_sources(modified,[CFG],repo=str(origin)))
            with self.assertRaisesRegex(RuntimeError,"已變動"):
                sync_sources([dict(CFG,name="Conflict")],[CFG],repo=str(origin))
            self.assertIn("New name",git(root,"--git-dir",str(origin),"show","main:sources.json"))
    def test_enabled_and_failure_retains_feed(self):
        import generate
        with tempfile.TemporaryDirectory() as tmp, patch.object(generate,"ROOT",Path(tmp)):
            with patch.object(generate,"fetch_page",return_value=(HTML,CFG["url"])):
                self.assertTrue(generate.run([CFG]))
            path=Path(tmp)/"feeds"/"example.xml"
            saved=path.read_bytes()
            with patch.object(generate,"fetch_page",side_effect=RuntimeError("network")):
                self.assertTrue(generate.run([CFG]))
            self.assertEqual(path.read_bytes(),saved)
            status=json.loads((Path(tmp)/"status.json").read_text(encoding="utf-8"))["sources"][0]
            self.assertEqual(status["state"],"error")
            self.assertEqual(status["failures"],1)
            with patch.object(generate,"fetch_page") as fetch:
                self.assertTrue(generate.run([dict(CFG,enabled=False)]))
                fetch.assert_not_called()
            self.assertEqual(path.read_bytes(),saved)

if __name__=="__main__":
    unittest.main()
