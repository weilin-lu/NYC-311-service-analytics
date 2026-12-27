"""Prepare local inference on Windows before launching Streamlit."""
import os
from pathlib import Path
import shutil
import subprocess
import time

import requests

from nyc311.ai.nyc311_qwen import MODEL

HOST = "http://127.0.0.1:11434"


def models():
    try:
        with requests.Session() as client:
            client.trust_env = False
            result = client.get(HOST + "/api/tags", timeout=2, allow_redirects=False)
            result.raise_for_status()
            return {entry["name"] for entry in result.json()["models"]}
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None


def prepare():
    installed = models()
    if installed and MODEL in installed:
        return True
    exe = shutil.which("ollama")
    if not exe and os.getenv("LOCALAPPDATA"):
        candidate = Path(os.environ["LOCALAPPDATA"]) / "Programs/Ollama/ollama.exe"
        if candidate.is_file():
            exe = str(candidate)
    if not exe:
        print("Install Ollama from https://ollama.com/download/windows then run Start.bat again.")
        return False
    env = dict(os.environ, OLLAMA_HOST=HOST, OLLAMA_NO_CLOUD="1")
    if installed is None:
        print("Starting local Ollama...")
        subprocess.Popen([exe, "serve"], env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        for _ in range(20):
            time.sleep(1)
            installed = models()
            if installed is not None:
                break
    if installed is None:
        print("Ollama isn't responding. Start Ollama and retry.")
        return False
    if MODEL not in installed:
        print(f"Downloading {MODEL} (about 2 GB). Keep this window open.", flush=True)
        if subprocess.run([exe, "pull", MODEL], env=env).returncode:
            return False
    return MODEL in (models() or set())


if __name__ == "__main__":
    raise SystemExit(0 if prepare() else 1)
