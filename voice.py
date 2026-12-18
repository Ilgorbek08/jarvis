"""Jarvis's ears and mouth: microphone, wake word, speech-to-text, text-to-speech."""

import asyncio
import collections
import os
import queue
import re
import tempfile
import threading
import time

import numpy as np

SAMPLE_RATE = 16000
FRAME = 1280  # 80 ms, what openWakeWord expects
FRAME_SEC = FRAME / SAMPLE_RATE

# Whisper sometimes "hears" these in silence or noise.
HALLUCINATIONS = {
    "", "thank you", "thank you.", "thanks for watching!", "you", ".",
    "продолжение следует...", "спасибо.", "субтитры сделал dimatorzok",
    "редактор субтитров а.семкин корректор а.егорова",
}


class Mic:
    def __init__(self, device=None):
        import sounddevice as sd
        self.q = queue.Queue()
        self.muted = False
        self.noise = 150.0  # running estimate of background loudness
        self.stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                                     blocksize=FRAME, device=device, callback=self._cb)
        self.stream.start()

    def _cb(self, indata, frames, t, status):
        if not self.muted:
            self.q.put(indata[:, 0].copy())

    def read(self, timeout=1.0):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def clear(self):
        while not self.q.empty():
            try:
                self.q.get_nowait()
            except queue.Empty:
                break


def rms(frame):
    return float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))


class WakeWord:
    def __init__(self, name="hey_jarvis", threshold=0.5):
        import openwakeword.utils
        from openwakeword.model import Model
        try:
            openwakeword.utils.download_models([name])
        except Exception:
            pass
        self.model = Model(wakeword_models=[name], inference_framework="onnx")
        self.threshold = threshold

    def wait(self, mic):
        """Block until the wake word is heard."""
        self.model.reset()
        mic.clear()
        while True:
            frame = mic.read()
            if frame is None or len(frame) != FRAME:
                continue
            level = rms(frame)
            if level < mic.noise * 3:
                mic.noise = 0.98 * mic.noise + 0.02 * level
            scores = self.model.predict(frame)
            if max(scores.values()) >= self.threshold:
                self.model.reset()
                mic.clear()
                return


def record_command(mic, start_timeout=5.0, silence_sec=1.0, max_sec=15.0, min_threshold=350):
    """Record one spoken command. Returns float32 audio, or None if nobody spoke."""
    mic.clear()
    threshold = max(mic.noise * 3.0, min_threshold)
    pre_roll = collections.deque(maxlen=5)
    frames, started, quiet, t0 = [], False, 0, time.time()
    while True:
        frame = mic.read()
        if frame is None:
            if not started and time.time() - t0 > start_timeout:
                return None
            continue
        loud = rms(frame) > threshold
        if not started:
            pre_roll.append(frame)
            if loud:
                started = True
                frames.extend(pre_roll)
            elif time.time() - t0 > start_timeout:
                return None
        else:
            frames.append(frame)
            quiet = 0 if loud else quiet + 1
            if quiet * FRAME_SEC >= silence_sec or len(frames) * FRAME_SEC >= max_sec:
                break
    return np.concatenate(frames).astype(np.float32) / 32768.0


class STT:
    def __init__(self, model_size="small", device="cpu", compute_type="int8", languages=("en", "ru", "uz")):
        from faster_whisper import WhisperModel
        self.model = WhisperModel(model_size, device=device, compute_type=compute_type)
        self.languages = list(languages or [])

    def transcribe(self, audio):
        segments, info = self.model.transcribe(audio, beam_size=5, vad_filter=True)
        lang = info.language
        if self.languages and lang not in self.languages:
            # Uzbek is often mistaken for Turkish/Kazakh etc: pick the likeliest allowed language.
            probs = dict(info.all_language_probs or [])
            lang = max(self.languages, key=lambda l: probs.get(l, 0.0))
            segments, info = self.model.transcribe(audio, language=lang, beam_size=5, vad_filter=True)
        text = " ".join(s.text.strip() for s in segments).strip()
        if text.lower() in HALLUCINATIONS:
            text = ""
        return text, lang


UZ_HINT = re.compile(r"(o'|g'|oʻ|gʻ|\b(va|uchun|bilan|men|siz|qanday|bugun|kerak|yaxshi|rahmat)\b)", re.I)


def pick_voice_lang(text, hint="en"):
    cyr = len(re.findall(r"[А-Яа-яЁёЎўҚқҒғҲҳ]", text))
    lat = len(re.findall(r"[A-Za-z]", text))
    if cyr > lat:
        return "ru"
    if hint == "uz" or UZ_HINT.search(text):
        return "uz"
    return "en"


def clean_for_speech(text):
    text = re.sub(r"\[(.*?)\]\(.*?\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#`>|]+", "", text)
    return re.sub(r"\s+", " ", text).strip()


class TTS:
    def __init__(self, voices, rate="+0%"):
        import pygame
        pygame.mixer.init()
        self.pygame = pygame
        self.voices = voices
        self.rate = rate
        self.lock = threading.Lock()
        self._offline = None

    def _edge(self, text, voice, path):
        import edge_tts
        asyncio.run(edge_tts.Communicate(text, voice, rate=self.rate).save(path))

    def _offline_say(self, text):
        if self._offline is None:
            import pyttsx3
            self._offline = pyttsx3.init()
        self._offline.say(text)
        self._offline.runAndWait()

    def say(self, text, lang_hint="en"):
        text = clean_for_speech(text)
        if not text:
            return
        lang = pick_voice_lang(text, lang_hint)
        voice = self.voices.get(lang) or self.voices.get("en")
        with self.lock:
            fd, path = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)
            try:
                self._edge(text, voice, path)
                music = self.pygame.mixer.music
                music.load(path)
                music.play()
                while music.get_busy():
                    time.sleep(0.05)
                music.unload()
            except Exception as e:
                print(f"(online voice failed: {e}; using offline voice)")
                try:
                    self._offline_say(text)
                except Exception as e2:
                    print("Offline voice failed too:", e2)
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass


def chime(up=True):
    """Short two-note beep: rising when Jarvis starts listening, falling when it gives up."""
    try:
        import sounddevice as sd
        sr = 22050
        notes = (660, 880) if up else (660, 440)
        tones = []
        for f in notes:
            t = np.linspace(0, 0.09, int(sr * 0.09), False)
            tones.append(0.25 * np.sin(2 * np.pi * f * t) * np.hanning(len(t)))
        sd.play(np.concatenate(tones).astype(np.float32), sr)
        sd.wait()
    except Exception:
        pass
