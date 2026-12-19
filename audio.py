"""DRIVEGUARD AI - alarm beeps and spoken alerts with a female voice."""
import queue
import threading
import time

import numpy as np
import pygame

import config as C


def make_wave(freq, duration, volume=0.6):
    """A beep as a list of numbers (a sine wave). freq=0 gives silence."""
    sample_rate = 44100
    t = np.linspace(0, duration, int(sample_rate * duration), False)
    wave = np.sin(2 * np.pi * freq * t)
    envelope = np.clip(np.minimum(t, duration - t) * 50, 0, 1)
    return (wave * envelope * volume * 32767).astype(np.int16)


class AudioManager:
    def __init__(self):
        self.muted = False
        self.sound_ok = False      # beeps ready
        self.voice_ok = False      # voice ready (it starts a moment later, in its own thread)
        self.sounds = {}
        self.last_played = {}
        self.last_spoken = {}
        self.speech_queue = queue.Queue(maxsize=1)
        self.speech_busy = threading.Event()
        self._start_beeps()
        if C.VOICE_ENABLED:
            threading.Thread(target=self._speech_worker, daemon=True).start()

    # ---------- beeps ----------
    def _start_beeps(self):
        try:
            pygame.mixer.init(frequency=44100, size=-16, channels=1)
            channels = pygame.mixer.get_init()[2]
        except pygame.error as error:
            print("Beep sound not available:", error)
            return

        def to_sound(audio):
            if channels == 2:
                audio = np.column_stack((audio, audio))
            return pygame.sndarray.make_sound(audio)

        self.sounds = {
            "drowsiness": to_sound(make_wave(1000, 0.8)),
            "phone": to_sound(np.concatenate([make_wave(1300, 0.2), make_wave(0, 0.1), make_wave(1300, 0.2)])),
            "distraction": to_sound(make_wave(800, 0.4)),
            "gaze": to_sound(np.concatenate([make_wave(650, 0.25), make_wave(0, 0.1), make_wave(650, 0.25)])),
            "yawn": to_sound(make_wave(500, 0.3)),
            "overspeed": to_sound(np.concatenate([
                make_wave(1500, 0.12), make_wave(0, 0.08),
                make_wave(1500, 0.12), make_wave(0, 0.08),
                make_wave(1500, 0.12)])),
        }
        self.sound_ok = True

    # ---------- voice (Windows speech, in its own thread) ----------
    @staticmethod
    def _pick_female(names, voices):
        for i in range(len(names)):
            try:
                if str(voices.Item(i).GetAttribute("Gender")).lower().startswith("f"):
                    return i
            except Exception:
                pass
        for hint in C.FEMALE_NAMES:
            for i, name in enumerate(names):
                if hint in name.lower():
                    return i
        return None

    def _speech_worker(self):
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            voices = speaker.GetVoices()
            names = [voices.Item(i).GetDescription() for i in range(voices.Count)]
            index = C.VOICE_INDEX if C.VOICE_INDEX is not None else self._pick_female(names, voices)
            if index is not None:
                speaker.Voice = voices.Item(index)
                print("Voice:", names[index])
            else:
                print("No female voice found, using the default voice.")
            speaker.Rate = C.VOICE_RATE
            speaker.Volume = 100
            self.voice_ok = True
        except Exception as error:
            print("Voice not available, using beeps only:", error)
            return

        while True:
            item = self.speech_queue.get()
            if item is None:
                break
            name, message, delay = item
            try:
                time.sleep(delay)                 # let the beep finish first
                if not self.muted:
                    speaker.Speak(message)        # waits here until she finishes
            except Exception as error:
                print("Voice error:", error)
            self.last_spoken[name] = time.time()
            self.speech_busy.clear()
        pythoncom.CoUninitialize()

    # ---------- used by the dashboard ----------
    def alert(self, sound_name, message):
        """Beep, then speak the reason. Never overlaps, and respects cooldowns."""
        if self.muted:
            return
        now = time.time()
        sound = self.sounds.get(sound_name) if self.sound_ok else None
        if self.voice_ok:
            if self.speech_busy.is_set() or now - self.last_spoken.get(sound_name, 0) < C.VOICE_COOLDOWN:
                return
            delay = 0.0
            if sound is not None and not pygame.mixer.get_busy():
                sound.play()
                delay = sound.get_length() + 0.1
            self.speech_busy.set()
            try:
                self.speech_queue.put_nowait((sound_name, message, delay))
            except queue.Full:
                self.speech_busy.clear()
        elif sound is not None:
            if pygame.mixer.get_busy() or now - self.last_played.get(sound_name, 0) < C.ALERT_COOLDOWN:
                return
            sound.play()
            self.last_played[sound_name] = now

    def toggle_mute(self):
        self.muted = not self.muted
        if self.muted and self.sound_ok:
            pygame.mixer.stop()
        return self.muted

    def status(self):
        if self.muted:
            return "Muted"
        if self.voice_ok and self.sound_ok:
            return "Beep + voice"
        if self.voice_ok:
            return "Voice only"
        if self.sound_ok:
            return "Beep only"
        return "Unavailable"

    def close(self):
        try:
            self.speech_queue.put_nowait(None)
        except queue.Full:
            pass
        if self.sound_ok:
            pygame.mixer.quit()