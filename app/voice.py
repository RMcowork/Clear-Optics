"""Turning a voice note into text on this computer, with faster-whisper (R-53).

    python3 -m app.voice --fetch      # download the model once (needs the package)

Optional. The app never downloads anything by itself: without the package or a
downloaded model, voice is reported as unavailable and typing still works. The
recording is not kept, and the text is shown to the employee before it is used.
"""

from __future__ import annotations

import argparse
import io
import os
import sys
import threading
from importlib.util import find_spec
from pathlib import Path

from app import settings

DEFAULT_MODEL = "small"
MAX_AUDIO = 5 * 1024 * 1024


class VoiceFailed(Exception):
    pass


class WhisperVoice:
    def __init__(self, path: str):
        self._path, self._model = path, None
        self._lock = threading.Lock()       # one recording at a time on the CPU

    @classmethod
    def load(cls, name: str, folder: Path) -> "WhisperVoice | None":
        """None if the package or the model is missing. Never downloads."""
        if find_spec("faster_whisper") is None:
            return None
        try:
            from faster_whisper.utils import download_model
            return cls(download_model(name, local_files_only=True, cache_dir=str(folder)))
        except Exception:       # not downloaded, or a name the package does not know
            return None

    def transcribe(self, audio: bytes) -> str:
        try:
            with self._lock:
                if self._model is None:
                    from faster_whisper import WhisperModel
                    self._model = WhisperModel(self._path, device="cpu", compute_type="int8")
                segments, _ = self._model.transcribe(io.BytesIO(audio), language="he",
                                                     vad_filter=True)
                return " ".join(s.text.strip() for s in segments).strip()
        except Exception as error:       # say why in the server log; no audio or text
            print(f"Voice transcription failed: {type(error).__name__}: {error}",
                  file=sys.stderr, flush=True)
            raise VoiceFailed(type(error).__name__) from None


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download the speech model once.")
    parser.add_argument("--fetch", action="store_true", required=True)
    parser.add_argument("--db", type=Path, default=Path("var/clear_optics.db"))
    parser.add_argument("--env-file", type=Path, default=settings.ENV_FILE,
                        help="where WHISPER_MODEL is read from")
    args = parser.parse_args(argv)
    if find_spec("faster_whisper") is None:
        print("Install it first: pip install -r requirements-voice.txt", file=sys.stderr)
        return 1
    from faster_whisper.utils import download_model
    found = settings.read(args.env_file, os.environ, ("WHISPER_",))
    name = found.get("WHISPER_MODEL") or DEFAULT_MODEL
    folder = args.db.parent / "models"
    download_model(name, cache_dir=str(folder))
    print(f"Model '{name}' is in {folder}. Restart the app.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
