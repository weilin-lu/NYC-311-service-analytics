import unittest
from unittest.mock import patch

import prepare_ollama as setup


class SetupTests(unittest.TestCase):
    @patch("prepare_ollama.subprocess.run")
    @patch("prepare_ollama.models", return_value={setup.MODEL})
    def test_existing_model_no_download(self, models, run):
        self.assertTrue(setup.prepare())
        run.assert_not_called()

    @patch("prepare_ollama.time.sleep")
    @patch("prepare_ollama.subprocess.Popen")
    @patch("prepare_ollama.subprocess.run")
    @patch("prepare_ollama.shutil.which", return_value="ollama.exe")
    @patch("prepare_ollama.models", side_effect=[None, set(), {setup.MODEL}])
    def test_start_and_pull(self, models, which, run, popen, sleep):
        run.return_value.returncode = 0
        self.assertTrue(setup.prepare())
        self.assertEqual(popen.call_args.args[0], ["ollama.exe", "serve"])
        self.assertEqual(run.call_args.args[0], ["ollama.exe", "pull", setup.MODEL])
        self.assertEqual(run.call_args.kwargs["env"]["OLLAMA_HOST"], "http://127.0.0.1:11434")
