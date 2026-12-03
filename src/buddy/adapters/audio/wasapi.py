from __future__ import annotations

import queue
import time

from buddy.adapters.audio.convert import to_mono_16k
from buddy.core.errors import AudioError
from buddy.core.ports import AudioChunk, AudioDevice

_INSTALL_HINT = 'Audio capture needs PyAudioWPatch (Windows only): python -m pip install -e ".[audio]"'
_CHUNK_S = 0.1


def _pyaudio():
    try:
        import pyaudiowpatch as pyaudio
    except ImportError as exc:
        raise AudioError(_INSTALL_HINT) from exc
    return pyaudio


def _wasapi(pa, pyaudio) -> dict:
    try:
        return pa.get_host_api_info_by_type(pyaudio.paWASAPI)
    except Exception as exc:  # noqa: BLE001
        raise AudioError(f"WASAPI is not available on this machine: {exc}") from exc


def list_devices() -> list[AudioDevice]:
    """WASAPI loopback devices (what the speakers play) and microphones."""
    pyaudio = _pyaudio()
    pa = pyaudio.PyAudio()
    try:
        api = _wasapi(pa, pyaudio)
        out: list[AudioDevice] = []
        for i in range(pa.get_device_count()):
            info = pa.get_device_info_by_index(i)
            if info.get("hostApi") != api["index"] or info.get("maxInputChannels", 0) < 1:
                continue
            loop = bool(info.get("isLoopbackDevice"))
            default = (i == api["defaultInputDevice"]) if not loop else False
            out.append(AudioDevice(i, info["name"], "loopback" if loop else "input",
                                   int(info["maxInputChannels"]), int(info["defaultSampleRate"]), default))
        # Mark the loopback that belongs to the default speakers.
        speakers = pa.get_device_info_by_index(api["defaultOutputDevice"])["name"]
        out = [AudioDevice(d.index, d.name, d.kind, d.channels, d.sample_rate,
                           d.is_default or (d.kind == "loopback" and speakers in d.name)) for d in out]
        return out
    finally:
        pa.terminate()


class WasapiSource:
    """Two streams, one queue. Callbacks only enqueue raw bytes; conversion happens in read().

    NOT verifiable in CI: it needs Windows audio. Report the traceback from a real run.
    """

    def __init__(self, loopback_device_id: int | None = None, mic_device_id: int | None = None):
        self._loop_id, self._mic_id = loopback_device_id, mic_device_id
        self._q: queue.Queue = queue.Queue(maxsize=3000)
        self._pa = None
        self._streams: list = []
        self._t0 = 0.0
        self._next: dict[str, float | None] = {"remote": None, "you": None}

    def _resolve(self, pa, pyaudio):
        api = _wasapi(pa, pyaudio)
        if self._loop_id is not None:
            loop = pa.get_device_info_by_index(self._loop_id)
            if not loop.get("isLoopbackDevice"):
                raise AudioError(f"Device {self._loop_id} is not a loopback device. See: buddy --list-devices")
        else:
            loop = pa.get_device_info_by_index(api["defaultOutputDevice"])
            if not loop.get("isLoopbackDevice"):
                match = [d for d in pa.get_loopback_device_info_generator() if loop["name"] in d["name"]]
                if not match:
                    raise AudioError(f"No loopback device found for the default speakers ({loop['name']}).")
                loop = match[0]
        mic_index = self._mic_id if self._mic_id is not None else api["defaultInputDevice"]
        if mic_index is None or mic_index < 0:
            raise AudioError("No default microphone found. Set BUDDY_MIC_DEVICE_ID (see buddy --list-devices).")
        return loop, pa.get_device_info_by_index(mic_index)

    def _open(self, pa, pyaudio, info: dict, stream: str):
        rate, channels = int(info["defaultSampleRate"]), int(info["maxInputChannels"])

        def callback(in_data, frame_count, time_info, status):  # runs on the audio thread: keep it tiny
            try:
                self._q.put_nowait((stream, in_data, channels, rate, time.monotonic()))
            except queue.Full:
                pass  # consumer stalled; dropping beats blocking the driver
            return (None, pyaudio.paContinue)

        try:
            s = pa.open(format=pyaudio.paInt16, channels=channels, rate=rate, input=True,
                        input_device_index=info["index"], frames_per_buffer=int(rate * _CHUNK_S),
                        stream_callback=callback)
        except Exception as exc:  # noqa: BLE001
            raise AudioError(f"Could not open {stream} device {info['index']} ({info['name']}): {exc}") from exc
        self._streams.append(s)

    def start(self) -> None:
        pyaudio = _pyaudio()
        self._pa = pyaudio.PyAudio()
        try:
            loop, mic = self._resolve(self._pa, pyaudio)
            self._t0 = time.monotonic()
            self._open(self._pa, pyaudio, loop, "remote")
            self._open(self._pa, pyaudio, mic, "you")
        except Exception:
            self.stop()
            raise

    def read(self, timeout: float = 1.0) -> AudioChunk | None:
        try:
            stream, raw, channels, rate, arrived = self._q.get(timeout=timeout)
        except queue.Empty:
            return None
        pcm = to_mono_16k(raw, channels, rate)
        dur = len(pcm) / 32000
        guess = (arrived - self._t0) - dur
        expected = self._next[stream]
        # Continuous streams keep sample-exact time; after a pause (loopback is silent) resync to the clock.
        t_start = expected if expected is not None and abs(guess - expected) < 0.25 else max(0.0, guess)
        self._next[stream] = t_start + dur
        return AudioChunk(stream, pcm, t_start)  # type: ignore[arg-type]

    def stop(self) -> None:
        for s in self._streams:
            try:
                s.stop_stream()
                s.close()
            except Exception:  # noqa: BLE001 - best effort
                pass
        self._streams = []
        if self._pa is not None:
            try:
                self._pa.terminate()
            except Exception:  # noqa: BLE001
                pass
            self._pa = None
