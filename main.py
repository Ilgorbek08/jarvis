"""Jarvis - a personal voice assistant for Windows, powered by Claude.

    python main.py           voice mode: say "Hey Jarvis", then your command
    python main.py --text    type instead of speaking (good for testing)
    python main.py --setup   download the speech models, then exit
"""

import argparse
import json
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
os.chdir(BASE_DIR)

DEFAULT_CONFIG = {
    "user_name": "",
    "city": "Tashkent",
    "model": "claude-haiku-5-5",
    "web_search": True,
    "web_search_tool": "web_search_20250305",
    "wake_word": "hey_jarvis",
    "wake_threshold": 0.5,
    "whisper_model": "small",
    "whisper_device": "cpu",
    "whisper_compute_type": "int8",
    "languages": ["en", "ru", "uz"],
    "voices": {"en": "en-GB-RyanNeural", "ru": "ru-RU-DmitryNeural", "uz": "uz-UZ-SardorNeural"},
    "speech_rate": "+5%",
    "follow_up_seconds": 6,
    "silence_seconds": 1.0,
    "max_command_seconds": 15,
    "min_speech_threshold": 350,
    "mic_device": None,
    "greeting": "Jarvis online. Say hey Jarvis when you need me.",
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    path = BASE_DIR / "config.json"
    if path.exists():
        cfg.update(json.loads(path.read_text(encoding="utf-8")))
    return cfg


def load_env():
    env = BASE_DIR / ".env"
    if env.exists():
        try:
            from dotenv import load_dotenv
            load_dotenv(env)
        except ImportError:
            for line in env.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"'))


def setup_models(cfg):
    print("Downloading wake word model...")
    import openwakeword.utils
    openwakeword.utils.download_models([cfg["wake_word"]])
    print(f"Downloading Whisper '{cfg['whisper_model']}' speech model (can take a few minutes)...")
    from faster_whisper import WhisperModel
    WhisperModel(cfg["whisper_model"], device=cfg["whisper_device"], compute_type=cfg["whisper_compute_type"])
    print("Models ready.")


def text_mode(brain, speak):
    print("Text mode. Type a message (or 'quit').")
    while True:
        try:
            text = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in ("quit", "exit"):
            break
        if not text:
            continue
        lang = "ru" if any("а" <= ch.lower() <= "я" for ch in text) else "en"
        reply = brain.ask(text, lang)
        print("Jarvis:", reply)
        if speak:
            speak(reply, lang)


def voice_mode(cfg, brain, skills):
    import voice

    print("Loading speech recognition...")
    stt = voice.STT(cfg["whisper_model"], cfg["whisper_device"], cfg["whisper_compute_type"], cfg["languages"])
    print("Loading voice...")
    tts = voice.TTS(cfg["voices"], cfg["speech_rate"])
    print("Loading wake word...")
    wake = voice.WakeWord(cfg["wake_word"], cfg["wake_threshold"])
    mic = voice.Mic(cfg["mic_device"])

    def speak(text, lang="en"):
        mic.muted = True  # don't let Jarvis hear itself
        try:
            tts.say(text, lang)
        finally:
            mic.clear()
            mic.muted = False

    skills.REMINDERS = skills.Reminders(lambda t: speak(f"Reminder: {t}", "en"))
    skills.REMINDERS.start()

    if cfg.get("greeting"):
        speak(cfg["greeting"])
    print("\nReady. Say 'Hey Jarvis'. (Ctrl+C to quit)")

    while True:
        wake.wait(mic)
        voice.chime(up=True)
        first = True
        while True:
            audio = voice.record_command(
                mic,
                start_timeout=6 if first else cfg["follow_up_seconds"],
                silence_sec=cfg["silence_seconds"],
                max_sec=cfg["max_command_seconds"],
                min_threshold=cfg["min_speech_threshold"],
            )
            if audio is None:
                if first:
                    voice.chime(up=False)
                break
            text, lang = stt.transcribe(audio)
            if not text:
                if first:
                    voice.chime(up=False)
                break
            print(f"\nYou ({lang}): {text}")
            reply = brain.ask(text, lang)
            print(f"Jarvis: {reply}")
            speak(reply, lang)
            first = False
            if skills.END_REQUESTED.is_set():
                skills.END_REQUESTED.clear()
                brain.reset()
                break
        print("\nWaiting for 'Hey Jarvis'...")


def main():
    parser = argparse.ArgumentParser(description="Jarvis voice assistant")
    parser.add_argument("--text", action="store_true", help="type instead of speaking")
    parser.add_argument("--mute", action="store_true", help="in text mode, don't speak replies")
    parser.add_argument("--setup", action="store_true", help="download speech models and exit")
    parser.add_argument("--list-mics", action="store_true", help="show microphones and exit")
    args = parser.parse_args()

    cfg = load_config()
    if args.setup:
        setup_models(cfg)
        return
    if args.list_mics:
        import sounddevice as sd
        print(sd.query_devices())
        return

    load_env()
    if not os.environ.get("ANTHROPIC_API_KEY", "").startswith("sk-"):
        print("No Anthropic API key found. Put it in the .env file next to main.py:\n"
              "  ANTHROPIC_API_KEY=sk-ant-...\nGet one at https://console.anthropic.com/")
        input("Press Enter to exit.")
        sys.exit(1)

    import skills
    from brain import Brain

    skills.DEFAULT_CITY = cfg.get("city") or skills.DEFAULT_CITY
    brain = Brain(cfg)

    try:
        if args.text:
            speak = None
            if not args.mute:
                import voice
                tts = voice.TTS(cfg["voices"], cfg["speech_rate"])
                speak = tts.say
            skills.REMINDERS = skills.Reminders(lambda t: print(f"\n[Reminder] {t}"))
            skills.REMINDERS.start()
            text_mode(brain, speak)
        else:
            voice_mode(cfg, brain, skills)
    except KeyboardInterrupt:
        print("\nGoodbye.")


if __name__ == "__main__":
    main()
