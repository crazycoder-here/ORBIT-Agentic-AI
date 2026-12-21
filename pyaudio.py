"""
pyaudio.py
Compatibility shim for ORBIT.

The project depends on **PyAudioWPatch**, which ships ready-made Windows wheels
(no C++ build tools, no PortAudio SDK) and exposes the identical PortAudio
binding - but under the module name ``pyaudiowpatch`` rather than ``pyaudio``.

This shim publishes that binding under the classic ``pyaudio`` name so that
``import pyaudio`` keeps working unchanged in agent.py.  If a genuine PyAudio
installation is present somewhere outside this project folder, that one is
preferred; otherwise PyAudioWPatch is used.

Nothing about the voice pipeline changes: ORBIT still captures raw 16 kHz PCM
with this binding and streams it straight into Gemini Live.
"""
import importlib
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))


def _load_real_pyaudio():
    """Try to import a genuine PyAudio that lives outside this folder."""
    saved = list(sys.path)
    saved_modules = dict(sys.modules)
    try:
        sys.path = [p for p in sys.path
                    if p and os.path.abspath(p) != _HERE]
        sys.modules.pop("pyaudio", None)
        return importlib.import_module("pyaudio")
    except Exception:
        sys.path = saved
        sys.modules.clear()
        sys.modules.update(saved_modules)
        return None


def _load_pyaudiowpatch():
    try:
        return importlib.import_module("pyaudiowpatch")
    except Exception:
        return None


_impl = _load_real_pyaudio() or _load_pyaudiowpatch()

if _impl is None:
    raise ImportError(
        "ORBIT has no audio backend available. Install one with:\n"
        "    pip install PyAudioWPatch\n"
        "(PyAudioWPatch provides the same 'pyaudio' API through the shim "
        "next to this file and needs no C++ build tools.)"
    )

for _name in dir(_impl):
    if not _name.startswith("__"):
        globals()[_name] = getattr(_impl, _name)

__all__ = [n for n in dir(_impl) if not n.startswith("_")]
