# Heyo, thanks for reading my code! 
# This is all open source and free to use, and I've added comments throughout to explain how it works. 
# If you have any questions or want to contribute, feel free to reach out or submit a pull request.
# - PianoMan0

import argparse
import ast
import hashlib
import ipaddress
import operator as op
import socket
import threading
import queue
import importlib
from pathlib import Path
from datetime import datetime
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
try:
    import speech_recognition as sr
except ImportError:
    sr = None


def _load_sounddevice():
    try:
        return importlib.import_module("sounddevice"), None
    except Exception as error:
        # PortAudio can fail to initialize when the host has no audio server.
        return None, error


sd, _sounddevice_import_error = _load_sounddevice()
from typing import List, Optional
import pyttsx3
import time
import random
import wikipedia
import logging
import os
import sys
import subprocess
import shutil
import xml.etree.ElementTree as ET
import requests
import json
import re
try:
    from googletrans import Translator
except Exception:
    Translator = None


class JokeGenerator:
    def __init__(self):
        self.jokes = {
            "general": [
                "Why don't programmers like nature? It has too many bugs.",
                "I've heard AI is going to take over the world. Just what I need, more work."
            ],
            "python": [
                "Why don't Python programmers like to play hide and seek? Because good luck hiding when they can just import os and find you.",
                "I told my Python program a joke. It didn't laugh because it couldn't find the 'humor' module."
            ],
        }

    def get_random_joke(self, category: Optional[str] = None) -> str:
        if category:
            cat = category.lower()
            if cat in self.jokes and self.jokes[cat]:
                return random.choice(self.jokes[cat])
            # fallback to general
            return random.choice(self.jokes.get("general", ["I have no jokes right now."]))
        # pick from all jokes
        all_j = sum(self.jokes.values(), [])
        return random.choice(all_j) if all_j else "I have no jokes right now."


class FactGenerator:
    def __init__(self):
        self.facts = [
            "The first computer mouse was made of wood!",
            "The first computer virus was created in 1983!",
            "The first computer programmer was Ada Lovelace!",
        ]

    def get_random_fact(self) -> str:
        return random.choice(self.facts)


class ReminderManager:
    def __init__(self):
        self.reminders = []  # list of tuples (timestamp, message)
        self.lock = threading.Lock()

    def add_reminder(self, duration: int, message: str):
        with self.lock:
            fire_at = time.time() + duration * 60
            self.reminders.append((fire_at, message))
        threading.Thread(target=self.remind, args=(duration, message), daemon=True).start()

    def list_reminders(self) -> List[str]:
        now = time.time()
        with self.lock:
            items = [f"in {int((fire_at-now)//60)}m: {msg}" if fire_at>now else f"due: {msg}" for fire_at, msg in self.reminders]
        return items

    def remind(self, duration: int, message: str):
        time.sleep(duration * 60)
        print(f"Reminder: {message}")


class LocalMusicPlayer:
    SUPPORTED_FORMATS = {".flac", ".mp3", ".ogg", ".wav"}
    MAX_LINK_SIZE = 50 * 1024 * 1024

    def __init__(self, music_directory=None, data_directory=None):
        self.music_directory = Path(
            music_directory or os.environ.get("FORTE_MUSIC_DIR", Path.home() / "Music")
        ).expanduser()
        data_root = (
            os.environ.get("LOCALAPPDATA")
            or os.environ.get("XDG_DATA_HOME")
            or str(Path.home() / ".local" / "share")
        )
        self.data_directory = (
            Path(data_directory).expanduser()
            if data_directory is not None
            else Path(data_root) / "Forte"
        )
        self.cache_directory = self.data_directory / "music"
        self.state_file = self.data_directory / "music_state.json"
        self.link_titles = {}
        self.link_sources = {}
        self.favorites = set()
        self.playlists = {}
        self.tracks = []
        self.current_index = None
        self.history = []
        self.shuffle_enabled = False
        self.repeat_mode = "off"
        self.volume = 0.7
        self.paused = False
        self.active = False
        self._pygame = None
        self._lock = threading.RLock()
        self._monitor_stop = threading.Event()
        self._monitor_thread = None
        self._started_at = None
        self._last_error = None
        self._load_state()

    def _load_state(self):
        try:
            with self.state_file.open("r", encoding="utf-8") as state_file:
                state = json.load(state_file)
            if not isinstance(state, dict):
                raise ValueError("music state must be a JSON object")
            for entry in state.get("links", []):
                if not isinstance(entry, dict):
                    continue
                url = entry.get("url")
                title = entry.get("title")
                if not isinstance(url, str) or not isinstance(title, str):
                    continue
                extension = Path(unquote(urlsplit(url).path)).suffix.lower()
                if extension not in self.SUPPORTED_FORMATS:
                    continue
                filename = hashlib.sha256(url.encode("utf-8")).hexdigest() + extension
                track = self.cache_directory / filename
                if track.is_file():
                    self.link_titles[str(track)] = title
                    self.link_sources[str(track)] = url
            favorites = state.get("favorites", [])
            if isinstance(favorites, list):
                self.favorites = {item for item in favorites if isinstance(item, str)}
            playlists = state.get("playlists", {})
            if isinstance(playlists, dict):
                self.playlists = {
                    name: [item for item in tracks if isinstance(item, str)]
                    for name, tracks in playlists.items()
                    if isinstance(name, str) and isinstance(tracks, list)
                }
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError) as error:
            logging.getLogger("Forte").warning("Could not load music library state: %s", error)

    def _save_state(self):
        self.data_directory.mkdir(parents=True, exist_ok=True)
        temporary_file = self.state_file.with_suffix(".tmp")
        state = {
            "links": [
                {"url": url, "title": self.link_titles[path]}
                for path, url in self.link_sources.items()
                if path in self.link_titles
            ],
            "favorites": sorted(self.favorites),
            "playlists": self.playlists,
        }
        with temporary_file.open("w", encoding="utf-8") as state_file:
            json.dump(state, state_file, ensure_ascii=False, indent=2)
        os.replace(temporary_file, self.state_file)

    def track_title(self, track):
        return self.link_titles.get(str(track), Path(track).stem)

    def _validate_audio_url(self, url):
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("Use a direct HTTP or HTTPS link to an audio file.")
        if parsed.username or parsed.password:
            raise ValueError("Music links must not contain embedded credentials.")
        extension = Path(unquote(parsed.path)).suffix.lower()
        if extension not in self.SUPPORTED_FORMATS:
            raise ValueError("Music links must point directly to an MP3, WAV, OGG, or FLAC file.")
        try:
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
        except ValueError as error:
            raise ValueError("The music link has an invalid port.") from error
        if port != (443 if parsed.scheme == "https" else 80):
            raise ValueError("Music links may only use the standard HTTP or HTTPS port.")
        try:
            addresses = {
                ipaddress.ip_address(result[4][0].split("%", 1)[0])
                for result in socket.getaddrinfo(
                    parsed.hostname, port, type=socket.SOCK_STREAM
                )
            }
        except (OSError, ValueError) as error:
            raise ValueError(f"Could not resolve the public music host: {error}") from error
        if not addresses or any(not address.is_global for address in addresses):
            raise ValueError("Music links must resolve only to public internet addresses.")
        return parsed, extension

    def add_link(self, url, title=None):
        url = url.strip()
        if len(url) > 2048:
            raise ValueError("The music link is too long.")
        parsed, extension = self._validate_audio_url(url)
        filename = hashlib.sha256(url.encode("utf-8")).hexdigest() + extension
        track = self.cache_directory / filename
        fallback_title = Path(unquote(parsed.path)).stem or parsed.hostname
        title = (title or fallback_title).strip()
        if not title:
            raise ValueError("Provide a title for this linked song.")

        with self._lock:
            if not track.is_file():
                self.cache_directory.mkdir(parents=True, exist_ok=True)
                temporary_file = track.with_suffix(track.suffix + ".part")
                try:
                    with requests.get(
                        url,
                        stream=True,
                        timeout=(5, 20),
                        allow_redirects=False,
                        headers={"User-Agent": "Forte/1.0"},
                    ) as response:
                        if response.is_redirect:
                            raise ValueError("Music links that redirect are not supported.")
                        response.raise_for_status()
                        if response.status_code != 200:
                            raise ValueError(
                                f"The music server returned HTTP {response.status_code}."
                            )
                        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                        if content_type and not (
                            content_type.startswith("audio/")
                            or content_type == "application/octet-stream"
                        ):
                            raise ValueError("The link did not return an audio file.")
                        content_length = response.headers.get("Content-Length")
                        if content_length and int(content_length) > self.MAX_LINK_SIZE:
                            raise ValueError("Music files from links are limited to 50 MB.")
                        downloaded = 0
                        with temporary_file.open("wb") as audio_file:
                            for chunk in response.iter_content(chunk_size=64 * 1024):
                                if not chunk:
                                    continue
                                downloaded += len(chunk)
                                if downloaded > self.MAX_LINK_SIZE:
                                    raise ValueError("Music files from links are limited to 50 MB.")
                                audio_file.write(chunk)
                    if downloaded == 0:
                        raise ValueError("The linked audio file is empty.")
                    os.replace(temporary_file, track)
                finally:
                    if temporary_file.exists():
                        temporary_file.unlink()

            self.link_titles[str(track)] = title
            self.link_sources[str(track)] = url
            self._save_state()
        return f"Added linked song '{title}'."

    def scan_library(self):
        local_tracks = []
        if self.music_directory.is_dir():
            local_tracks = [
                path
                for path in self.music_directory.rglob("*")
                if path.is_file() and path.suffix.lower() in self.SUPPORTED_FORMATS
            ]
        linked_tracks = [
            Path(path) for path in self.link_titles if Path(path).is_file()
        ]
        if not local_tracks and not linked_tracks and not self.music_directory.is_dir():
            raise FileNotFoundError(
                f"Music folder not found: {self.music_directory}. "
                "Set one with 'set music folder <path>'."
            )
        return sorted(
            set(local_tracks + linked_tracks),
            key=lambda path: str(path).casefold(),
        )

    def search(self, query):
        query = query.strip().casefold()
        if not query:
            return []
        return [
            track for track in self.scan_library()
            if query in self.track_title(track).casefold() or query in str(track.parent).casefold()
        ]

    def set_library(self, directory):
        path = Path(directory).expanduser()
        if not path.is_dir():
            raise FileNotFoundError(f"Music folder not found: {path}")
        with self._lock:
            self.stop()
            self.music_directory = path
            self.tracks = []
            self.current_index = None
            self.history.clear()
        return self.scan_library()

    def _get_pygame(self):
        if self._pygame is None:
            try:
                self._pygame = importlib.import_module("pygame")
            except ImportError as error:
                raise RuntimeError(
                    "Music playback requires pygame-ce (it provides the pygame import). "
                    "Install it in this Python environment with 'python -m pip install "
                    "pygame-ce', or install project dependencies with 'python -m pip "
                    "install -r requirements.txt'. Do not install the separate pygame "
                    "package, which may need to compile SDL from source."
                ) from error
        if not self._pygame.mixer.get_init():
            try:
                self._pygame.mixer.init()
            except self._pygame.error as error:
                detail = str(error).casefold()
                if sys.platform.startswith("linux") and (
                    "audio device" in detail or "alsa" in detail or "unknown pcm" in detail
                ):
                    raise RuntimeError(
                        "No audio output device is available. This Linux session has no "
                        "working ALSA default device or active PulseAudio/PipeWire server. "
                        "Connect/configure an audio output device or run Forte inside a "
                        "desktop audio session; headless sessions cannot play audible music."
                    ) from error
                raise RuntimeError(f"Could not initialize audio output: {error}") from error
        return self._pygame

    def _load_current(self):
        if self.current_index is None or not self.tracks:
            raise RuntimeError("There is no music track selected.")
        pygame = self._get_pygame()
        track = self.tracks[self.current_index]
        pygame.mixer.music.load(str(track))
        pygame.mixer.music.set_volume(self.volume)
        pygame.mixer.music.play()
        self.paused = False
        self.active = True
        self._started_at = time.monotonic()
        self._last_error = None
        if self._monitor_thread is None or not self._monitor_thread.is_alive():
            self._monitor_stop.clear()
            self._monitor_thread = threading.Thread(
                target=self._monitor_playback, daemon=True
            )
            self._monitor_thread.start()
        return track

    def _monitor_playback(self):
        while not self._monitor_stop.wait(0.25):
            with self._lock:
                if not self.active or self.paused:
                    continue
                if time.monotonic() - self._started_at < 1:
                    continue
                try:
                    if not self._pygame.mixer.music.get_busy():
                        self._advance(natural=True)
                except Exception:
                    logging.getLogger("Forte").exception("Music playback failed")
                    self.active = False
                    self._started_at = None
                    self._last_error = "Playback failed while advancing the music queue."

    def play(self, query=None):
        with self._lock:
            if query is None and self.paused:
                self._get_pygame().mixer.music.unpause()
                self.paused = False
                self.active = True
                return f"Resumed {self.current_track().name}."
            if query is not None:
                matches = self.search(query)
                if not matches:
                    return f"No music tracks matched '{query}'."
                self.tracks = matches
                self.current_index = 0
                self.history.clear()
            elif not self.tracks:
                self.tracks = self.scan_library()
                if not self.tracks:
                    return f"No supported music files found in {self.music_directory}."
                self.current_index = 0
                self.history.clear()
            elif self.current_index is None:
                self.current_index = 0
                self.history.clear()
            elif self.active:
                return f"Already playing {self.current_track().name}."
            track = self._load_current()
            return f"Playing {self.track_title(track)}."

    def current_track(self):
        if self.current_index is None or not self.tracks:
            return None
        return self.tracks[self.current_index]

    def pause(self):
        with self._lock:
            if not self.active or self.paused:
                return "Music is not playing."
            self._get_pygame().mixer.music.pause()
            self.paused = True
            return f"Paused {self.track_title(self.current_track())}."

    def resume(self):
        with self._lock:
            if not self.paused:
                return "Music is not paused."
            self._get_pygame().mixer.music.unpause()
            self.paused = False
            self.active = True
            return f"Resumed {self.track_title(self.current_track())}."

    def stop(self):
        with self._lock:
            if self._pygame is not None and self.active:
                self._pygame.mixer.music.stop()
            self.active = False
            self.paused = False
            self._started_at = None
            return "Music stopped."

    def _advance(self, natural=False):
        if self.current_index is None or not self.tracks:
            return "There is no music track to skip."
        if natural and self.repeat_mode == "one":
            track = self._load_current()
            return f"Playing {self.track_title(track)}."

        old_index = self.current_index
        if self.shuffle_enabled:
            choices = [index for index in range(len(self.tracks)) if index != old_index]
            if choices:
                next_index = random.choice(choices)
            elif self.repeat_mode == "all":
                next_index = old_index
            else:
                self.active = False
                self._started_at = None
                return "Reached the end of the music queue."
        else:
            next_index = old_index + 1
            if next_index >= len(self.tracks):
                if self.repeat_mode == "all":
                    next_index = 0
                else:
                    self.active = False
                    self._started_at = None
                    return "Reached the end of the music queue."

        self.history.append(old_index)
        self.current_index = next_index
        track = self._load_current()
        return f"Playing {self.track_title(track)}."

    def next(self):
        with self._lock:
            return self._advance()

    def previous(self):
        with self._lock:
            if self.current_index is None or not self.tracks:
                return "There is no music track to go back to."
            if not self.history:
                return "This is the first track in the music queue."
            self.current_index = self.history.pop()
            track = self._load_current()
            return f"Playing {self.track_title(track)}."

    def add_to_queue(self, query):
        matches = self.search(query)
        if not matches:
            return f"No music tracks matched '{query}'."
        with self._lock:
            self.tracks.extend(matches)
        return f"Added {len(matches)} track(s) to the music queue."

    def favorite_current(self, enabled=True):
        with self._lock:
            track = self.current_track()
            if track is None:
                return "No music track is selected."
            key = str(track)
            if enabled:
                self.favorites.add(key)
                response = f"Added {self.track_title(track)} to favorites."
            else:
                if key not in self.favorites:
                    return f"{self.track_title(track)} is not in favorites."
                self.favorites.remove(key)
                response = f"Removed {self.track_title(track)} from favorites."
            self._save_state()
            return response

    def list_favorites(self):
        tracks = sorted(
            (Path(path) for path in self.favorites if Path(path).is_file()),
            key=lambda track: self.track_title(track).casefold(),
        )
        if not tracks:
            return "You have no saved music favorites."
        return "Music favorites: " + "; ".join(
            f"{index + 1}. {self.track_title(track)}"
            for index, track in enumerate(tracks[:20])
        )

    def play_favorites(self):
        tracks = sorted(
            (Path(path) for path in self.favorites if Path(path).is_file()),
            key=lambda track: self.track_title(track).casefold(),
        )
        if not tracks:
            return "You have no playable music favorites."
        with self._lock:
            self.tracks = tracks
            self.current_index = 0
            self.history.clear()
            track = self._load_current()
        return f"Playing favorites, starting with {self.track_title(track)}."

    def save_playlist(self, name):
        name = name.strip()
        if not name or len(name) > 60:
            return "Playlist names must be between 1 and 60 characters."
        with self._lock:
            if not self.tracks:
                return "There are no tracks in the queue to save."
            existing = next(
                (saved for saved in self.playlists if saved.casefold() == name.casefold()),
                None,
            )
            playlist_name = existing or name
            self.playlists[playlist_name] = [str(track) for track in self.tracks]
            self._save_state()
        return f"Saved playlist '{playlist_name}' with {len(self.tracks)} track(s)."

    def play_playlist(self, name):
        playlist_name = next(
            (saved for saved in self.playlists if saved.casefold() == name.strip().casefold()),
            None,
        )
        if playlist_name is None:
            return f"Playlist '{name}' was not found."
        tracks = [Path(path) for path in self.playlists[playlist_name] if Path(path).is_file()]
        if not tracks:
            return f"Playlist '{playlist_name}' has no available music files."
        with self._lock:
            self.tracks = tracks
            self.current_index = 0
            self.history.clear()
            track = self._load_current()
        return f"Playing playlist '{playlist_name}', starting with {self.track_title(track)}."

    def list_playlists(self):
        if not self.playlists:
            return "You have no saved playlists."
        return "Playlists: " + "; ".join(
            f"{name} ({len(tracks)} tracks)"
            for name, tracks in sorted(self.playlists.items(), key=lambda item: item[0].casefold())
        )

    def delete_playlist(self, name):
        playlist_name = next(
            (saved for saved in self.playlists if saved.casefold() == name.strip().casefold()),
            None,
        )
        if playlist_name is None:
            return f"Playlist '{name}' was not found."
        with self._lock:
            del self.playlists[playlist_name]
            self._save_state()
        return f"Deleted playlist '{playlist_name}'."

    def queue_status(self):
        with self._lock:
            if not self.tracks:
                return "The music queue is empty."
            return "Music queue: " + "; ".join(
                f"{index + 1}. {self.track_title(track)}"
                for index, track in enumerate(self.tracks[:20])
            )

    def clear_queue(self):
        with self._lock:
            self.stop()
            self.tracks = []
            self.current_index = None
            self.history.clear()
        return "Music queue cleared."

    def set_volume(self, percent):
        if not 0 <= percent <= 100:
            return "Music volume must be between 0 and 100."
        with self._lock:
            self.volume = percent / 100
            if self._pygame is not None:
                self._pygame.mixer.music.set_volume(self.volume)
            return f"Music volume set to {percent}%."

    def status(self):
        with self._lock:
            track = self.current_track()
            if track is None:
                return "No music is selected."
            if self.paused:
                state = "paused"
            elif self.active:
                state = "playing"
            else:
                state = "stopped"
            response = (
                f"Music is {state}: {self.track_title(track)}. "
                f"Volume {round(self.volume * 100)}%, repeat {self.repeat_mode}, "
                f"shuffle {'on' if self.shuffle_enabled else 'off'}."
            )
            if self._last_error:
                response += f" Last error: {self._last_error}"
            return response

    def close(self):
        self._monitor_stop.set()
        self.stop()
        if self._monitor_thread is not None:
            self._monitor_thread.join(timeout=1)


class _SoundDeviceAudioStream:
    def __init__(self, stream):
        self._stream = stream

    def read(self, size: int) -> bytes:
        audio, _overflowed = self._stream.read(size)
        return bytes(audio)


_AudioSourceBase = sr.AudioSource if sr is not None else object


class _SoundDeviceAudioSource(_AudioSourceBase):
    CHUNK = 1024
    SAMPLE_RATE = 16000
    SAMPLE_WIDTH = 2

    def __init__(self, device_index=None):
        self.device_index = device_index
        self.stream = None
        self._input_stream = None

    def __enter__(self):
        if sd is None:
            raise RuntimeError("sounddevice is not installed")
        self._input_stream = sd.RawInputStream(
            samplerate=self.SAMPLE_RATE,
            blocksize=self.CHUNK,
            device=self.device_index,
            channels=1,
            dtype="int16",
        )
        try:
            self._input_stream.start()
        except Exception:
            self._input_stream.close()
            self._input_stream = None
            raise
        self.stream = _SoundDeviceAudioStream(self._input_stream)
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if self._input_stream is not None:
            self._input_stream.stop()
            self._input_stream.close()
            self._input_stream = None
            self.stream = None


class SpeechAssistant:
    def __init__(self):
        # logger first so any initialization failures can be recorded
        self.logger = logging.getLogger("Forte")
        # initialize TTS engine with fallbacks
        try:
            # Try to initialize multiple TTS backends and prefer SAPI on Windows
            self.engine = None
            self._sapi_voice = None
            # try pyttsx3 first (cross-platform)
            try:
                self.engine = pyttsx3.init()
                try:
                    self.engine.setProperty("rate", 150)
                    self.engine.setProperty("volume", 1.0)
                except Exception:
                    pass
                try:
                    self._voices = self.engine.getProperty("voices") or []
                except Exception:
                    self._voices = []
            except Exception:
                self.engine = None
                self._voices = []

            # On Windows prefer direct SAPI via comtypes if available (more reliable)
            if sys.platform.startswith("win"):
                try:
                    from comtypes.client import CreateObject

                    try:
                        self._sapi_voice = CreateObject("SAPI.SpVoice")
                    except Exception:
                        self._sapi_voice = None
                except Exception:
                    self._sapi_voice = None

            # tts considered available if either backend exists
            self._tts_available = bool(self.engine or self._sapi_voice)
        except Exception:
            self.logger.exception("TTS engine initialization failed")
            self.engine = None
            self._voices = []
            self._sapi_voice = None
            self._tts_available = False
        self.joke_generator = JokeGenerator()
        self.fact_generator = FactGenerator()
        self.reminder_manager = ReminderManager()
        self.enable_tts = True
        # `self.logger` already set above
        # speaking flag to avoid re-capturing TTS audio
        self._speaking = threading.Event()
        # conversation context
        self.last_user_message: Optional[str] = None
        self.last_response: Optional[str] = None
        self.conversation_history: List[str] = []
        self.default_lat = 39.6374
        self.default_lon = -75.6001
        # Safety flags -- default to unsafe actions disabled
        self.allow_apps = False
        self.allow_volume = False
        self.stopwatch_started_at = None
        self.stopwatch_elapsed = 0.0
        self.aliases = {
            "hi": "hello",
            "hey": "hello",
            "what's your name": "what is your name",
            "whats your name": "what is your name",
        }
        # Limits to avoid resource exhaustion
        self.max_timers = 5
        self._timer_count = 0
        self._timer_lock = threading.Lock()
        # Notes, logs, and reminders should be stored in a writable directory.
        # When frozen, prefer the executable directory; otherwise use the source dir.
        try:
            if getattr(sys, "frozen", False):
                data_dir = os.path.dirname(sys.executable) or os.getcwd()
            else:
                data_dir = os.path.dirname(__file__) or os.getcwd()
            # If the chosen data_dir is not a real directory (e.g., inside a zip),
            # fall back to the current working directory.
            if not os.path.isdir(data_dir):
                data_dir = os.getcwd()
            try:
                os.makedirs(data_dir, exist_ok=True)
            except Exception:
                data_dir = os.getcwd()
        except Exception:
            data_dir = os.getcwd()

        self.notes_file = os.path.join(data_dir, "notes.json")
        self.tasks_file = os.path.join(data_dir, "tasks.json")
        self.birthday_file = os.path.join(data_dir, "birthday.json")
        self.conversation_log = os.path.join(data_dir, "conversation.log")
        try:
            if not os.path.exists(self.notes_file):
                with open(self.notes_file, "w", encoding="utf-8") as f:
                    f.write("[]")
        except Exception:
            self.logger.exception("Failed to initialize notes file")

        # reminders persistence file
        self.reminders_file = os.path.join(data_dir, "reminders.json")
        try:
            # load persisted reminders (list of dicts with fire_at and message)
            if os.path.exists(self.reminders_file):
                with open(self.reminders_file, "r", encoding="utf-8") as rf:
                    data = json.load(rf)
                    now = time.time()
                    for item in data:
                        try:
                            fire_at = float(item.get("fire_at", now))
                            msg = item.get("message", "Reminder")
                            if fire_at > now:
                                self.reminder_manager.reminders.append((fire_at, msg))
                                # start thread for pending reminder
                                t = threading.Thread(target=self.reminder_manager.remind, args=((fire_at-now)/60, msg), daemon=True)
                                t.start()
                        except Exception:
                            continue
        except Exception:
            self.logger.exception("Failed to load reminders")

        # Prefer sounddevice so microphone support does not depend on PyAudio.
        self._mic_device_index = None
        self._audio_backend = None
        self._mic_available = self._detect_microphone()
        self.music_player = LocalMusicPlayer()

    def _detect_microphone(self) -> bool:
        if sr is None:
            self.logger.debug("SpeechRecognition is not installed")
            return False

        if sd is None and _sounddevice_import_error is not None:
            self.logger.debug(
                "sounddevice microphone backend is unavailable: %s. "
                "On Ubuntu/Debian, install PortAudio with `sudo apt install libportaudio2` "
                "and run Forte in a session with an active PulseAudio/PipeWire server.",
                _sounddevice_import_error,
            )

        if self._detect_sounddevice_microphone():
            self._audio_backend = "sounddevice"
            return True

        # Keep compatibility with environments that already have PyAudio.
        try:
            with sr.Microphone():
                self._audio_backend = "pyaudio"
                return True
        except Exception as default_error:
            try:
                device_names = sr.Microphone.list_microphone_names()
            except Exception as error:
                self.logger.debug(
                    "No usable default microphone and input devices could not be enumerated: %s",
                    error,
                )
                return False

            for index, name in enumerate(device_names):
                try:
                    with sr.Microphone(device_index=index):
                        pass
                except Exception as error:
                    self.logger.debug("Could not open microphone %r: %s", name, error)
                    continue
                self._mic_device_index = index
                self._audio_backend = "pyaudio"
                self.logger.debug("Using microphone %r (device %d)", name, index)
                return True

            self.logger.debug(
                "No usable microphone found; default input failed: %s", default_error
            )
            return False

    def _detect_sounddevice_microphone(self) -> bool:
        if sd is None:
            return False

        try:
            with _SoundDeviceAudioSource():
                return True
        except Exception as default_error:
            try:
                devices = sd.query_devices()
            except Exception as error:
                self.logger.debug("Could not enumerate sounddevice inputs: %s", error)
                return False

            for index, device in enumerate(devices):
                if device.get("max_input_channels", 0) <= 0:
                    continue
                try:
                    with _SoundDeviceAudioSource(device_index=index):
                        pass
                except Exception as error:
                    self.logger.debug(
                        "Could not open sounddevice input %r: %s",
                        device.get("name", index),
                        error,
                    )
                    continue
                self._mic_device_index = index
                self.logger.debug(
                    "Using sounddevice microphone %r (device %d)",
                    device.get("name", index),
                    index,
                )
                return True

            self.logger.debug(
                "No usable sounddevice input found; default input failed: %s",
                default_error,
            )
            return False

    def speak(self, text: str) -> None:
        # Always record the last response and history so text mode still works
        self.last_response = text
        self.conversation_history.append(f"Assistant: {text}")
        try:
            with open(self.conversation_log, "a", encoding="utf-8") as cf:
                cf.write(f"Assistant: {text}\n")
        except Exception:
            self.logger.debug("Failed to write conversation log")

        # Always print assistant output so the user sees responses even if TTS fails
        try:
            print(f"Assistant: {text}")
        except Exception:
            self.logger.info("Assistant (print) unavailable: %s", text)

        if not self.enable_tts:
            return

        # Try SAPI (Windows) first if available, then pyttsx3, then PowerShell
        try:
            self._speaking.set()
            # primary: direct SAPI via comtypes (Windows)
            if getattr(self, "_sapi_voice", None) is not None:
                try:
                    # comtypes SAPI object has Speak method
                    self._sapi_voice.Speak(text)
                    return
                except Exception:
                    self.logger.exception("SAPI (comtypes) TTS failed; falling back")

            # secondary: pyttsx3
            if self._tts_available and getattr(self, "engine", None) is not None:
                try:
                    self.engine.say(text)
                    self.engine.runAndWait()
                    return
                except Exception:
                    self.logger.exception("pyttsx3 TTS engine failed; attempting PowerShell fallback")

            # Use native speech commands when pyttsx3 cannot provide audio.
            self._system_tts(text)
        finally:
            # give a short buffer to ensure microphone doesn't pick up the TTS :sob:
            time.sleep(0.25)
            self._speaking.clear()

    def list_voices(self) -> List[str]:
        out = []
        try:
            if getattr(self, "_voices", None):
                for i, v in enumerate(self._voices):
                    name = getattr(v, 'name', None) or getattr(v, 'id', '')
                    out.append(f"{i}: {name}")
            elif getattr(self, "_sapi_voice", None) is not None:
                try:
                    vs = self._sapi_voice.GetVoices()
                    count = int(getattr(vs, 'Count', 0))
                    for i in range(count):
                        try:
                            token = vs.Item(i)
                            name = ""
                            try:
                                name = token.GetDescription()
                            except Exception:
                                try:
                                    name = str(token)
                                except Exception:
                                    name = f"voice_{i}"
                            out.append(f"{i}: {name}")
                        except Exception:
                            continue
                except Exception:
                    pass
        except Exception:
            self.logger.exception("Failed to list voices")
        return out

    def set_voice(self, index: int) -> str:
        try:
            # Prefer pyttsx3 voices if available
            if getattr(self, "engine", None) and getattr(self, "_voices", None):
                if index < 0 or index >= len(self._voices):
                    return f"Voice index out of range (0..{len(self._voices)-1})."
                self.engine.setProperty('voice', self._voices[index].id)
                return f"Voice set to {getattr(self._voices[index], 'name', self._voices[index].id)}"

            # Fallback to SAPI voices on Windows
            sapi = getattr(self, "_sapi_voice", None)
            if sapi is not None:
                vs = sapi.GetVoices()
                count = int(getattr(vs, 'Count', 0))
                if index < 0 or index >= count:
                    return f"Voice index out of range (0..{max(0,count-1)})."
                token = vs.Item(index)
                try:
                    sapi.Voice = token
                except Exception:
                    try:
                        sapi.SetVoice(token)
                    except Exception:
                        pass
                try:
                    name = token.GetDescription()
                except Exception:
                    try:
                        name = str(token)
                    except Exception:
                        name = f"voice_{index}"
                return f"Voice set to {name}"

            return "No TTS voices available."
        except Exception:
            self.logger.exception("Failed to set voice")
            return "Failed to set voice."

    def _powershell_tts(self, text: str) -> None:
        # Best-effort fallback using Windows System.Speech via PowerShell
        if not sys.platform.startswith("win"):
            return
        try:
            # escape single quotes for PowerShell single-quoted string
            esc = text.replace("'", "''")
            cmd = f"Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{esc}')"
            subprocess.run(["powershell", "-NoProfile", "-Command", cmd], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            self.logger.exception("PowerShell TTS fallback failed")

    def _system_tts(self, text: str) -> None:
        if sys.platform.startswith("win"):
            self._powershell_tts(text)
            return

        if sys.platform == "darwin":
            executable = shutil.which("say")
        else:
            executable = shutil.which("espeak-ng") or shutil.which("espeak")

        if not executable:
            if not getattr(self, "_tts_unavailable_warning_logged", False):
                self.logger.debug(
                    "No speech output backend is available; responses will be printed. "
                    "On Ubuntu/Debian, install one with: sudo apt install espeak-ng"
                )
                self._tts_unavailable_warning_logged = True
            return

        try:
            subprocess.run(
                [executable, text],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            self.logger.exception("Native text-to-speech fallback failed")

    def listen(self) -> Optional[str]:
        if sr is None:
            return None

        # If no microphone backend was detected, avoid attempting to open it.
        if not getattr(self, "_mic_available", False):
            return None

        recognizer = sr.Recognizer()
        if getattr(self, "_audio_backend", None) == "sounddevice":
            source_context = _SoundDeviceAudioSource(
                device_index=getattr(self, "_mic_device_index", None)
            )
        else:
            source_context = sr.Microphone(
                device_index=getattr(self, "_mic_device_index", None)
            )
        with source_context as source:
            # wait if we're speaking to avoid feedback
            while self._speaking.is_set():
                time.sleep(0.05)
            try:
                # set some reasonable timeouts so we don't hang forever
                audio = recognizer.listen(source, timeout=6, phrase_time_limit=12)
                text = recognizer.recognize_google(audio, language='en-US')
                return text
            except sr.WaitTimeoutError:
                return None
            except sr.UnknownValueError:
                # be concise; avoid speaking over background noise
                self.speak("Sorry, I didn't catch that.")
                return None
            except sr.RequestError as e:
                self.speak(f"Sorry, there was an error; {e}")
                return None

    def calculate(self, expression: str) -> str:
        try:
            math_text = expression.lower().replace("calculate", "").strip()
            math_text = (
                math_text.replace("plus", "+")
                .replace("minus", "-")
                .replace("times", "*")
                .replace("x", "*")
                .replace("divided by", "/")
            )

            def safe_eval(expr: str):
                operators = {
                    ast.Add: op.add,
                    ast.Sub: op.sub,
                    ast.Mult: op.mul,
                    ast.Div: op.truediv,
                    ast.Pow: op.pow,
                    ast.USub: op.neg,
                }

                def _eval(node):
                    if isinstance(node, ast.Constant):
                        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                            return node.value
                        raise ValueError("Only numeric constants are supported")
                    if isinstance(node, ast.BinOp):
                        return operators[type(node.op)](_eval(node.left), _eval(node.right))
                    if isinstance(node, ast.UnaryOp):
                        return operators[type(node.op)](_eval(node.operand))
                    raise ValueError("Unsupported expression")

                node = ast.parse(expr, mode="eval").body
                return _eval(node)

            result = str(safe_eval(math_text))
            return result
        except Exception:
            self.logger.exception("Calculation error")
            return "Sorry, I couldn't perform that calculation."

    def search_wikipedia(self, query: str) -> str:
        try:
            result = wikipedia.summary(query, sentences=2)
            self.speak(result)
            return result
        except Exception:
            self.logger.exception("Wikipedia search failed")
            return "Sorry, I couldn't find anything on Wikipedia."

    def get_weather(
        self,
        city: Optional[str] = None,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        forecast_days: int = 1,
    ) -> str:
        """Fetch current conditions or daily forecasts using api.weather.gov.
        If lat/lon provided, use them. If city provided, geocode it. If none provided, use defaults.
        """
        if forecast_days < 1 or forecast_days > 7:
            return "Choose a forecast length from 1 to 7 days."
        try:
            if lat is None or lon is None:
                if city:
                    geo_url = "https://nominatim.openstreetmap.org/search"
                    gr = requests.get(
                        geo_url,
                        params={"q": city, "format": "json", "limit": 1},
                        headers={"User-Agent": "Forte/1.0 (email@example.com)"},
                        timeout=10,
                    )
                    gr.raise_for_status()
                    results = gr.json()
                    if not results:
                        return f"I couldn't find the location {city}."
                    lat = float(results[0]["lat"])
                    lon = float(results[0]["lon"])
                else:
                    lat = self.default_lat
                    lon = self.default_lon

            headers = {"User-Agent": "Forte/1.0 (email@example.com)", "Accept": "application/ld+json"}
            points_url = f"https://api.weather.gov/points/{lat},{lon}"
            pr = requests.get(points_url, headers=headers, timeout=10)
            pr.raise_for_status()
            pdata = pr.json()
            forecast_url = pdata.get("properties", {}).get("forecast")
            location_name = pdata.get("properties", {}).get("relativeLocation", {}).get("properties", {}).get("city")
            if not forecast_url:
                return "Weather service did not return a forecast for that location."

            fr = requests.get(forecast_url, headers=headers, timeout=10)
            fr.raise_for_status()
            fdata = fr.json()
            periods = fdata.get("properties", {}).get("periods", [])
            if not periods:
                return "No forecast data available."
            loc_display = city if city else (location_name or f"{lat},{lon}")
            if forecast_days > 1:
                day_periods = [period for period in periods if period.get("isDaytime") is True]
                if not day_periods:
                    return "No daily forecast data available."
                entries = [
                    (
                        f"{period.get('name', 'Day')}: "
                        f"{period.get('shortForecast', 'conditions unavailable')}, "
                        f"{period.get('temperature', 'unknown')} "
                        f"{period.get('temperatureUnit', '')}"
                    )
                    for period in day_periods[:forecast_days]
                ]
                resp = f"{len(entries)}-day forecast for {loc_display}: " + "; ".join(entries) + "."
            else:
                p = periods[0]
                name = p.get("name", "Now")
                short = p.get("shortForecast", "")
                temp = p.get("temperature")
                unit = p.get("temperatureUnit", "")
                resp = f"{name} in {loc_display}: {short}, {temp} {unit}."
            self.speak(resp)
            return resp
        except Exception:
            self.logger.exception("Weather lookup failed")
            return "Sorry, I couldn't fetch the weather."

    def set_timer(self, seconds: int, message: str = "Timer complete") -> bool:
        with self._timer_lock:
            if self._timer_count >= self.max_timers:
                self.speak("Too many timers running; please wait before adding another.")
                return False
            self._timer_count += 1

        def _timer():
            try:
                time.sleep(seconds)
                text = f"Timer: {message}"
                self.speak(text)
            except Exception:
                self.logger.exception("Timer failed")
            finally:
                with self._timer_lock:
                    self._timer_count = max(0, self._timer_count - 1)

        timer_thread = threading.Thread(target=_timer, daemon=True)
        try:
            timer_thread.start()
        except Exception:
            with self._timer_lock:
                self._timer_count = max(0, self._timer_count - 1)
            self.logger.exception("Failed to start timer")
            self.speak("The timer could not be started.")
            return False
        return True

    def start_pomodoro(self, minutes: int = 25) -> str:
        if not 1 <= minutes <= 240:
            response = "Choose a Pomodoro duration between 1 and 240 minutes."
            self.speak(response)
            return response
        if not self.set_timer(minutes * 60, "Pomodoro complete"):
            return "The Pomodoro timer could not be started."
        response = f"Pomodoro started for {minutes} minutes."
        self.speak(response)
        return response

    def convert_units(self, text: str) -> Optional[str]:
        match = re.fullmatch(
            r"convert\s+(-?\d+(?:\.\d+)?)\s+(.+?)\s+to\s+(.+?)[.!?]?",
            text.strip(),
            re.I,
        )
        if not match:
            return None

        amount = float(match.group(1))
        source = match.group(2).strip().casefold()
        target = match.group(3).strip().casefold()
        units = {
            "m": ("length", 1, "m"), "meter": ("length", 1, "m"),
            "meters": ("length", 1, "m"), "metre": ("length", 1, "m"),
            "metres": ("length", 1, "m"), "km": ("length", 1000, "km"),
            "kilometer": ("length", 1000, "km"), "kilometers": ("length", 1000, "km"),
            "kilometre": ("length", 1000, "km"), "kilometres": ("length", 1000, "km"),
            "cm": ("length", 0.01, "cm"), "centimeter": ("length", 0.01, "cm"),
            "centimeters": ("length", 0.01, "cm"), "mm": ("length", 0.001, "mm"),
            "millimeter": ("length", 0.001, "mm"), "millimeters": ("length", 0.001, "mm"),
            "mi": ("length", 1609.344, "mi"), "mile": ("length", 1609.344, "mi"),
            "miles": ("length", 1609.344, "mi"), "yd": ("length", 0.9144, "yd"),
            "yard": ("length", 0.9144, "yd"), "yards": ("length", 0.9144, "yd"),
            "ft": ("length", 0.3048, "ft"), "foot": ("length", 0.3048, "ft"),
            "feet": ("length", 0.3048, "ft"), "in": ("length", 0.0254, "in"),
            "inch": ("length", 0.0254, "in"), "inches": ("length", 0.0254, "in"),
            "g": ("mass", 1, "g"), "gram": ("mass", 1, "g"), "grams": ("mass", 1, "g"),
            "kg": ("mass", 1000, "kg"), "kilogram": ("mass", 1000, "kg"),
            "kilograms": ("mass", 1000, "kg"), "lb": ("mass", 453.59237, "lb"),
            "lbs": ("mass", 453.59237, "lb"), "pound": ("mass", 453.59237, "lb"),
            "pounds": ("mass", 453.59237, "lb"), "oz": ("mass", 28.349523125, "oz"),
            "ounce": ("mass", 28.349523125, "oz"), "ounces": ("mass", 28.349523125, "oz"),
            "l": ("volume", 1, "L"), "liter": ("volume", 1, "L"),
            "liters": ("volume", 1, "L"), "litre": ("volume", 1, "L"),
            "litres": ("volume", 1, "L"), "ml": ("volume", 0.001, "mL"),
            "milliliter": ("volume", 0.001, "mL"), "milliliters": ("volume", 0.001, "mL"),
            "gal": ("volume", 3.785411784, "gal"), "gallon": ("volume", 3.785411784, "gal"),
            "gallons": ("volume", 3.785411784, "gal"),
        }
        temperature_units = {
            "c": "C", "°c": "C", "celsius": "C",
            "f": "F", "°f": "F", "fahrenheit": "F",
            "k": "K", "kelvin": "K",
        }
        source_temp = temperature_units.get(source)
        target_temp = temperature_units.get(target)
        if source_temp or target_temp:
            if not source_temp or not target_temp:
                return "Temperature conversions need Celsius, Fahrenheit, or Kelvin on both sides."
            if source_temp == "C":
                converted = amount + 273.15
            elif source_temp == "F":
                converted = (amount - 32) * 5 / 9 + 273.15
            else:
                converted = amount
            if converted < 0:
                return "Temperature cannot be below absolute zero."
            if target_temp == "C":
                converted -= 273.15
            elif target_temp == "F":
                converted = (converted - 273.15) * 9 / 5 + 32
            result = f"{converted:.2f}".rstrip("0").rstrip(".")
            return f"{amount:g} {source_temp} = {result} {target_temp}."

        source_unit = units.get(source)
        target_unit = units.get(target)
        if not source_unit and not target_unit:
            return None
        if not source_unit or not target_unit:
            return "One of those units is not supported."
        if source_unit[0] != target_unit[0]:
            return "Those units measure different things and cannot be converted."
        converted = amount * source_unit[1] / target_unit[1]
        result = f"{converted:.4f}".rstrip("0").rstrip(".")
        return f"{amount:g} {source_unit[2]} = {result} {target_unit[2]}."

    def get_time_in_timezone(self, timezone_name: str) -> str:
        aliases = {
            "new york": "America/New_York",
            "los angeles": "America/Los_Angeles",
            "chicago": "America/Chicago",
            "london": "Europe/London",
            "paris": "Europe/Paris",
            "tokyo": "Asia/Tokyo",
            "sydney": "Australia/Sydney",
        }
        name = timezone_name.strip()
        zone_name = aliases.get(name.casefold(), name)
        try:
            zone = ZoneInfo(zone_name)
        except ZoneInfoNotFoundError:
            return f"I don't recognize the time zone '{timezone_name}'. Use an IANA zone such as Europe/Paris."
        local_time = datetime.now(zone).strftime("%I:%M %p %Z").lstrip("0")
        return f"The time in {zone_name} is {local_time}."

    def days_until(self, date_text: str) -> str:
        normalized_date = re.sub(
            r"(?<=\d)(?:st|nd|rd|th)\b",
            "",
            date_text.strip(),
            flags=re.I,
        )
        date_formats = (
            "%Y-%m-%d",
            "%B %d, %Y",
            "%B %d %Y",
            "%b %d, %Y",
            "%b %d %Y",
            "%m/%d/%Y",
        )
        target = None
        for date_format in date_formats:
            try:
                target = datetime.strptime(normalized_date, date_format).date()
                break
            except ValueError:
                continue
        if target is None:
            return (
                "Use a date with a year, such as 2027-01-01, January 1, 2027, "
                "or 01/01/2027."
            )
        difference = (target - datetime.now().date()).days
        if difference == 0:
            return f"{target.isoformat()} is today."
        if difference > 0:
            return f"{target.isoformat()} is in {difference} day(s)."
        return f"{target.isoformat()} was {abs(difference)} day(s) ago."

    def set_birthday(self, date_text: str) -> str:
        normalized_date = re.sub(
            r"(?<=\d)(?:st|nd|rd|th)\b",
            "",
            date_text.strip(),
            flags=re.I,
        )
        birthday = None
        for date_format in ("%B %d %Y", "%b %d %Y", "%m/%d %Y"):
            try:
                birthday = datetime.strptime(f"{normalized_date} 2000", date_format).date()
                break
            except ValueError:
                continue
        if birthday is None:
            return "Give your birthday as a month and day, such as 'June 15' or '06/15'."
        try:
            Path(self.birthday_file).parent.mkdir(parents=True, exist_ok=True)
            with open(self.birthday_file, "w", encoding="utf-8") as birthday_file:
                json.dump({"month": birthday.month, "day": birthday.day}, birthday_file)
        except OSError as error:
            return f"Couldn't save your birthday: {error}"
        return f"Your birthday is saved as {birthday.strftime('%B')} {birthday.day}."

    @staticmethod
    def _next_annual_date(month: int, day: int, today):
        year = today.year
        while True:
            try:
                target = datetime(year, month, day).date()
            except ValueError:
                year += 1
                continue
            if target >= today:
                return target
            year += 1

    def days_until_named_event(self, event: str) -> Optional[str]:
        normalized_event = re.sub(r"\s+", " ", event.strip().casefold())
        normalized_event = normalized_event.replace("’", "'")
        holidays = {
            "new year's day": ("New Year's Day", 1, 1),
            "new years day": ("New Year's Day", 1, 1),
            "valentine's day": ("Valentine's Day", 2, 14),
            "valentines day": ("Valentine's Day", 2, 14),
            "independence day": ("Independence Day", 7, 4),
            "fourth of july": ("Independence Day", 7, 4),
            "4th of july": ("Independence Day", 7, 4),
            "halloween": ("Halloween", 10, 31),
            "christmas": ("Christmas", 12, 25),
            "christmas day": ("Christmas", 12, 25),
        }
        if normalized_event in ("my birthday", "birthday"):
            try:
                with open(self.birthday_file, "r", encoding="utf-8") as birthday_file:
                    birthday = json.load(birthday_file)
            except FileNotFoundError:
                return "Tell me your birthday first, for example 'set my birthday to June 15'."
            except (OSError, json.JSONDecodeError) as error:
                return f"Couldn't read your saved birthday: {error}"
            if (
                not isinstance(birthday, dict)
                or type(birthday.get("month")) is not int
                or type(birthday.get("day")) is not int
            ):
                return "Your saved birthday is invalid; set it again with 'set my birthday to June 15'."
            name, month, day = "Your birthday", birthday["month"], birthday["day"]
        elif normalized_event in holidays:
            name, month, day = holidays[normalized_event]
        else:
            return None

        try:
            datetime(2000, month, day)
        except ValueError:
            return "Your saved date is invalid."
        today = datetime.now().date()
        try:
            target = self._next_annual_date(month, day, today)
        except (OverflowError, ValueError):
            return "The saved date is invalid."
        difference = (target - today).days
        if difference == 0:
            return f"{name} is today ({target.isoformat()})."
        return f"{name} is in {difference} day(s) ({target.isoformat()})."

    @staticmethod
    def calculate_tip(amount: float, percentage: float) -> str:
        if amount < 0 or percentage < 0:
            return "Bill amount and tip percentage must not be negative."
        tip = amount * percentage / 100
        total = amount + tip
        return f"Tip: ${tip:.2f}. Total: ${total:.2f}."

    @staticmethod
    def count_text(text: str, mode: str) -> str:
        if mode == "words":
            count = len(text.split())
            return f"{count} word(s)."
        return f"{len(text)} character(s)."

    @staticmethod
    def convert_text_case(text: str, mode: str) -> str:
        converters = {
            "uppercase": str.upper,
            "lowercase": str.lower,
            "title case": str.title,
        }
        return converters[mode](text)

    def _read_tasks(self):
        try:
            with open(self.tasks_file, "r", encoding="utf-8") as tasks_file:
                tasks = json.load(tasks_file)
        except FileNotFoundError:
            return []
        if not isinstance(tasks, list) or any(
            not isinstance(task, dict)
            or not isinstance(task.get("id"), int)
            or not isinstance(task.get("text"), str)
            or not isinstance(task.get("completed"), bool)
            for task in tasks
        ):
            raise ValueError("Task list data is invalid.")
        return tasks

    def _write_tasks(self, tasks):
        path = Path(self.tasks_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_suffix(path.suffix + ".tmp")
        with temporary_path.open("w", encoding="utf-8") as tasks_file:
            json.dump(tasks, tasks_file, ensure_ascii=False, indent=2)
        os.replace(temporary_path, path)

    def _task_command(self, command: str) -> Optional[str]:
        match = re.fullmatch(
            r"(?:search|find)\s+tasks?\s+(?:for|about)\s+(.+)",
            command.strip(),
            re.I,
        )
        if match:
            query = match.group(1).strip()
            if not query:
                return "Tell me what to search for."
            try:
                tasks = self._read_tasks()
            except (OSError, ValueError) as error:
                return f"Couldn't search tasks: {error}"
            matches = [
                task for task in tasks
                if query.casefold() in task["text"].casefold()
            ]
            if not matches:
                return f"No tasks matched '{query}'."
            return "Matching tasks: " + "; ".join(
                f"{task['id']}. {'[x]' if task['completed'] else '[ ]'} {task['text']}"
                for task in matches
            )

        if command.strip().casefold() in ("list tasks", "show tasks"):
            try:
                tasks = self._read_tasks()
            except (OSError, ValueError) as error:
                return f"Couldn't read tasks: {error}"
            if not tasks:
                return "Your task list is empty."
            return "Tasks: " + "; ".join(
                f"{task['id']}. {'[x]' if task['completed'] else '[ ]'} {task['text']}"
                for task in tasks
            )

        match = re.fullmatch(r"add task\s+(.+)", command.strip(), re.I)
        if match:
            text = match.group(1).strip()
            if not text:
                return "Please provide task text."
            try:
                tasks = self._read_tasks()
                task_id = max((task["id"] for task in tasks), default=0) + 1
                tasks.append({"id": task_id, "text": text, "completed": False})
                self._write_tasks(tasks)
            except (OSError, ValueError) as error:
                return f"Couldn't save task: {error}"
            return f"Added task {task_id}: {text}"

        match = re.fullmatch(r"(complete|delete) task\s+(\d+)", command.strip(), re.I)
        if match:
            action, task_id = match.group(1).casefold(), int(match.group(2))
            try:
                tasks = self._read_tasks()
                task = next((item for item in tasks if item["id"] == task_id), None)
                if task is None:
                    return f"Task {task_id} was not found."
                if action == "delete":
                    tasks.remove(task)
                    self._write_tasks(tasks)
                    return f"Deleted task {task_id}."
                if task["completed"]:
                    return f"Task {task_id} is already complete."
                task["completed"] = True
                self._write_tasks(tasks)
            except (OSError, ValueError) as error:
                return f"Couldn't update task: {error}"
            return f"Completed task {task_id}: {task['text']}"
        return None

    def flip_coin(self) -> str:
        result = random.choice(("Heads", "Tails"))
        response = f"The coin landed on {result.lower()}."
        self.speak(response)
        return response

    def roll_dice(self, count: int = 1, sides: int = 6) -> str:
        count = max(1, min(count, 20))
        sides = max(2, min(sides, 100))
        rolls = [random.randint(1, sides) for _ in range(count)]
        total = sum(rolls)
        if count == 1:
            response = f"You rolled {rolls[0]}."
        else:
            response = f"You rolled {', '.join(map(str, rolls))}. Total: {total}."
        self.speak(response)
        return response

    def random_number(self, minimum: int = 1, maximum: int = 100) -> str:
        minimum, maximum = sorted((minimum, maximum))
        minimum = max(-1000000000, minimum)
        maximum = min(1000000000, maximum)
        if minimum > maximum:
            minimum, maximum = maximum, minimum
        result = random.randint(minimum, maximum)
        response = f"Random number: {result}"
        self.speak(response)
        return response

    def start_stopwatch(self) -> str:
        if getattr(self, "stopwatch_started_at", None) is not None:
            response = "The stopwatch is already running."
        else:
            self.stopwatch_started_at = time.monotonic()
            self.stopwatch_elapsed = 0.0
            response = "Stopwatch started."
        self.speak(response)
        return response

    def stopwatch_status(self) -> str:
        elapsed = getattr(self, "stopwatch_elapsed", 0.0)
        started_at = getattr(self, "stopwatch_started_at", None)
        if started_at is not None:
            elapsed += time.monotonic() - started_at
        if elapsed <= 0:
            response = "The stopwatch is not started."
        else:
            seconds = int(elapsed)
            hours, seconds = divmod(seconds, 3600)
            minutes, seconds = divmod(seconds, 60)
            if hours:
                display = f"{hours} hours, {minutes} minutes, {seconds} seconds"
            elif minutes:
                display = f"{minutes} minutes, {seconds} seconds"
            else:
                display = f"{seconds} seconds"
            response = f"Stopwatch: {display}"
        self.speak(response)
        return response

    def stop_stopwatch(self) -> str:
        started_at = getattr(self, "stopwatch_started_at", None)
        if started_at is None:
            response = "The stopwatch is not started."
        else:
            elapsed = getattr(self, "stopwatch_elapsed", 0.0)
            elapsed += time.monotonic() - started_at
            self.stopwatch_started_at = None
            self.stopwatch_elapsed = 0.0
            seconds = int(elapsed)
            hours, seconds = divmod(seconds, 3600)
            minutes, seconds = divmod(seconds, 60)
            if hours:
                display = f"{hours} hours, {minutes} minutes, {seconds} seconds"
            elif minutes:
                display = f"{minutes} minutes, {seconds} seconds"
            else:
                display = f"{seconds} seconds"
            response = f"Stopwatch stopped at {display}"
        self.speak(response)
        return response

    # Volume control (Windows - uses pycaw if available)
    def set_volume(self, percent: int) -> str:
        if not self.allow_volume:
            return "Volume control is disabled. Run with --allow-volume to enable."
        try:
            if not sys.platform.startswith("win"):
                return "Volume control is only supported on Windows."
            if percent < 0 or percent > 100:
                return "Please provide a volume between 0 and 100."
            # Try pycaw (preferred)
            try:
                from ctypes import cast, POINTER
                from comtypes import CLSCTX_ALL
                from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
                speakers = AudioUtilities.GetSpeakers()
                interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                volume = cast(interface, POINTER(IAudioEndpointVolume))
                volume.SetMasterVolumeLevelScalar(percent / 100.0, None)
                msg = f"Volume set to {percent}%"
                self.speak(msg)
                return msg
            except Exception:
                self.logger.debug("pycaw not available or failed; volume control not performed")
                return "Volume control is not available (pycaw/comtypes not installed)."
        except Exception:
            self.logger.exception("Failed to set volume")
            return "Sorry, I couldn't change the volume."

    def get_volume(self) -> str:
        if not self.allow_volume:
            return "Volume control is disabled. Run with --allow-volume to enable."
        try:
            if not sys.platform.startswith("win"):
                return "Volume info is only supported on Windows."
            try:
                from ctypes import cast, POINTER
                from comtypes import CLSCTX_ALL
                from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
                speakers = AudioUtilities.GetSpeakers()
                interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                volume = cast(interface, POINTER(IAudioEndpointVolume))
                val = volume.GetMasterVolumeLevelScalar()
                pct = int(round(val * 100))
                msg = f"Current volume is {pct}%"
                self.speak(msg)
                return msg
            except Exception:
                self.logger.debug("pycaw not available; cannot read volume")
                return "Volume information not available (pycaw/comtypes not installed)."
        except Exception:
            self.logger.exception("Failed to get volume")
            return "Sorry, I couldn't read the volume."

    def open_app(self, app_name: str) -> str:
        if not self.allow_apps:
            return "Opening applications is disabled. Run with --allow-apps to enable."
        try:
            name = app_name.strip().lower()
            # Apps
            mapping = {
                "notepad": "notepad.exe",
                "edge": "msedge",
            }
            cmd = mapping.get(name, name)
            # If it's a known exe, try to launch via which or startfile
            found = shutil.which(cmd)
            if found:
                subprocess.Popen([found], shell=False)
                msg = f"Opening {app_name}"
                self.speak(msg)
                return msg
            # try startfile (works for registered protocols/paths)
            try:
                os.startfile(cmd)
                msg = f"Opening {app_name}"
                self.speak(msg)
                return msg
            except Exception:
                # fallback: try to run directly (may work for commands in PATH)
                try:
                    subprocess.Popen([cmd], shell=True)
                    msg = f"Opening {app_name}"
                    self.speak(msg)
                    return msg
                except Exception:
                    self.logger.exception("Failed to open app %s", app_name)
                    return f"I couldn't open {app_name}."
        except Exception:
            self.logger.exception("open_app failed")
            return "Sorry, I couldn't open that application."

    def get_latest_news(self, source: str = "google") -> str:
        try:
            # Use Google News RSS as default (no API key required)
            if source == "google":
                url = "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en"
            else:
                url = "http://feeds.bbci.co.uk/news/rss.xml"
            r = requests.get(url, timeout=10)
            r.raise_for_status()
            root = ET.fromstring(r.content)
            items = root.findall('.//item')[:5]
            headlines = []
            for it in items:
                title = it.find('title').text if it.find('title') is not None else None
                link = it.find('link').text if it.find('link') is not None else None
                if title:
                    headlines.append((title, link))
            if not headlines:
                return "No news items found."
            self.speak("Here are the top headlines:")
            for title, link in headlines:
                self.speak(title)
            return "; ".join([h[0] for h in headlines])
        except Exception:
            self.logger.exception("News fetch failed")
            return "Sorry, I couldn't fetch the latest news."

    def convert_currency(self, amount: float, from_curr: str, to_curr: str) -> str:
        try:
            url = "https://api.exchangerate.host/convert"
            params = {"from": from_curr.upper(), "to": to_curr.upper(), "amount": amount}
            r = requests.get(url, params=params, timeout=10)
            r.raise_for_status()
            data = r.json()
            if not data.get("success", True):
                return "Currency conversion failed."
            result = data.get("result")
            resp = f"{amount} {from_curr.upper()} = {result:.2f} {to_curr.upper()}"
            self.speak(resp)
            return resp
        except Exception:
            self.logger.exception("Currency conversion failed")
            return "Sorry, I couldn't convert currencies right now."

    def translate_text(self, text: str, dest: str) -> str:
        if Translator is None:
            self.logger.warning("googletrans not installed")
            return "Translation feature requires the 'googletrans' package. Please install it."
        try:
            translator = Translator()
            res = translator.translate(text, dest=dest)
            resp = f"Translation ({res.src} -> {res.dest}): {res.text}"
            self.speak(resp)
            return resp
        except Exception:
            self.logger.exception("Translation failed")
            return "Sorry, I couldn't translate that."

    def get_traffic(self, origin: str, destination: str) -> str:
        api_key = os.environ.get("GOOGLE_MAPS_API_KEY")
        if not api_key:
            return "Google Maps API key not set."
        try:
            url = "https://maps.googleapis.com/maps/api/directions/json"
            params = {
                "origin": origin,
                "destination": destination,
                "departure_time": "now",
                "key": api_key,
            }
            r = requests.get(url, params=params, timeout=10)
            r.raise_for_status()
            data = r.json()
            if data.get("status") != "OK":
                return f"Traffic API error: {data.get('status')}"
            route = data["routes"][0]
            leg = route["legs"][0]
            duration = leg.get("duration", {}).get("text")
            duration_in_traffic = leg.get("duration_in_traffic", {}).get("text")
            summary = route.get("summary", "")
            if duration_in_traffic:
                resp = f"Route {summary}: estimated time in current traffic {duration_in_traffic} (normal {duration})."
            else:
                resp = f"Route {summary}: estimated travel time {duration}."
            self.speak(resp)
            return resp
        except Exception:
            self.logger.exception("Traffic lookup failed")
            return "Sorry, I couldn't fetch traffic information."

    # Notes (persisted to notes.json)
    def _read_notes(self):
        try:
            with open(self.notes_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []

    def _write_notes(self, notes):
        try:
            with open(self.notes_file, "w", encoding="utf-8") as f:
                json.dump(notes, f, ensure_ascii=False, indent=2)
        except Exception:
            self.logger.exception("Failed to write notes")

    def add_note(self, text: str) -> str:
        notes = self._read_notes()
        note = {"id": int(time.time()), "text": text}
        notes.append(note)
        self._write_notes(notes)
        self.speak("Note saved.")
        return "Note saved."

    def list_notes(self) -> List[str]:
        notes = self._read_notes()
        if not notes:
            self.speak("You have no notes.")
            return []
        for n in notes:
            self.speak(f"Note {n['id']}: {n['text']}")
        return [n["text"] for n in notes]

    def delete_note(self, note_id: str) -> str:
        notes = self._read_notes()
        new = [n for n in notes if str(n.get("id")) != str(note_id)]
        if len(new) == len(notes):
            return "Note not found."
        self._write_notes(new)
        self.speak("Note deleted.")
        return "Note deleted."

    def search_notes(self, query: str) -> str:
        query = query.strip()
        if not query:
            return "Tell me what to search for."
        try:
            with open(self.notes_file, "r", encoding="utf-8") as notes_file:
                notes = json.load(notes_file)
        except FileNotFoundError:
            return "No saved notes matched your search."
        except (OSError, json.JSONDecodeError) as error:
            return f"Couldn't search notes: {error}"
        if not isinstance(notes, list) or any(
            not isinstance(note, dict)
            or not isinstance(note.get("text"), str)
            for note in notes
        ):
            return "Couldn't search notes: saved note data is invalid."
        matches = [
            note for note in notes
            if query.casefold() in note["text"].casefold()
        ]
        if not matches:
            return f"No notes matched '{query}'."
        return "Matching notes: " + "; ".join(
            f"{note.get('id', 'unknown')}: {note['text']}"
            for note in matches
        )

    def define_word(self, word: str) -> str:
        try:
            url = f"https://api.dictionaryapi.dev/api/v2/entries/en/{word}"
            r = requests.get(url, timeout=20)
            r.raise_for_status()
            data = r.json()
            meanings = data[0].get("meanings", [])
            if not meanings:
                return "No definition found."
            defs = meanings[0].get("definitions", [])
            if not defs:
                return "No definition found."
            definition = defs[0].get("definition")
            example = defs[0].get("example")
            resp = f"{word}: {definition}"
            if example:
                resp += f" Example: {example}"
            self.speak(resp)
            return resp
        except Exception:
            self.logger.exception("Definition lookup failed")
            return "Sorry, I couldn't find a definition."

    def set_reminder(self, duration: int, message: str) -> None:
        self.reminder_manager.add_reminder(duration, message)

    def _music_command(self, command):
        player = getattr(self, "music_player", None)
        command = command.strip()
        lowered = command.casefold()
        if player is None:
            music_commands = {
                "play", "play music", "play songs", "pause", "pause music",
                "resume", "resume music", "continue music", "stop", "stop music",
                "next", "next song", "skip", "skip song", "previous",
                "previous song", "previous track", "back", "list music",
                "show music", "show music library", "show music queue",
                "music queue", "list music queue", "clear music queue",
                "clear queue", "music status", "what's playing", "now playing",
                "favorite song", "favorite this song", "unfavorite song",
                "remove favorite", "show favorites", "list favorites", "play favorites",
                "list playlists",
            }
            music_prefixes = (
                "play ", "search music", "queue music", "shuffle music",
                "music shuffle", "repeat music", "music repeat", "music volume",
                "set music volume", "music folder", "set music folder",
                "add music link", "save playlist", "play playlist",
                "delete playlist",
            )
            if lowered not in music_commands and not lowered.startswith(music_prefixes):
                return None
            return "The music player is not initialized."
        try:
            if lowered in ("help", ""):
                return (
                    "Music commands: play music or play <title>, pause music, resume music, "
                    "stop music, next song, previous song, search music for <title>, "
                    "add music link <URL> as <title>, queue music <title>, list music, "
                    "show music queue, clear music queue, "
                    "shuffle music on|off, repeat music off|all|one, music volume <0-100>, "
                    "favorite song, play favorites, save/play/delete playlist <name>, "
                    "and set music folder <path>."
                )
            if lowered in ("play", "play music", "play songs"):
                return player.play()
            if lowered == "play favorites":
                return player.play_favorites()
            match = re.fullmatch(r"play playlist\s+(.+)", command, re.I)
            if match:
                return player.play_playlist(match.group(1).strip())
            match = re.fullmatch(r"(?:play|play song|play the song)\s+(.+)", command, re.I)
            if match:
                return player.play(match.group(1).strip())
            if lowered in ("pause", "pause music"):
                return player.pause()
            if lowered in ("resume", "resume music", "continue music"):
                return player.resume()
            if lowered in ("stop", "stop music"):
                return player.stop()
            if lowered in ("next", "next song", "skip", "skip song"):
                return player.next()
            if lowered in ("previous", "previous song", "back", "previous track"):
                return player.previous()
            if lowered in ("list music", "show music", "show music library"):
                tracks = player.scan_library()
                if not tracks:
                    return f"No supported music files found in {player.music_directory}."
                shown = "; ".join(
                    f"{index + 1}. {player.track_title(track)}"
                    for index, track in enumerate(tracks[:20])
                )
                suffix = f" (and {len(tracks) - 20} more)" if len(tracks) > 20 else ""
                return f"Music library: {shown}{suffix}"
            if lowered in ("show music queue", "music queue", "list music queue"):
                return player.queue_status()
            if lowered in ("clear music queue", "clear queue"):
                return player.clear_queue()
            if lowered in ("music status", "what's playing", "now playing"):
                return player.status()
            if lowered in ("favorite song", "favorite this song"):
                return player.favorite_current()
            if lowered in ("unfavorite song", "remove favorite"):
                return player.favorite_current(enabled=False)
            if lowered in ("show favorites", "list favorites"):
                return player.list_favorites()
            if lowered == "list playlists":
                return player.list_playlists()
            match = re.fullmatch(r"save playlist\s+(.+)", command, re.I)
            if match:
                return player.save_playlist(match.group(1).strip())
            match = re.fullmatch(r"delete playlist\s+(.+)", command, re.I)
            if match:
                return player.delete_playlist(match.group(1).strip())
            match = re.fullmatch(
                r"add music link\s+(https?://\S+?)(?:\s+as\s+(.+))?",
                command,
                re.I,
            )
            if match:
                return player.add_link(match.group(1).rstrip(".,!?"), match.group(2))
            match = re.fullmatch(r"search music(?: for)?\s+(.+)", command, re.I)
            if match:
                query = match.group(1).strip()
                tracks = player.search(query)
                if not tracks:
                    return f"No music tracks matched '{query}'."
                shown = "; ".join(
                    f"{index + 1}. {player.track_title(track)}"
                    for index, track in enumerate(tracks[:20])
                )
                suffix = f" (and {len(tracks) - 20} more)" if len(tracks) > 20 else ""
                return f"Found {len(tracks)} track(s): {shown}{suffix}"
            match = re.fullmatch(r"queue music\s+(.+)", command, re.I)
            if match:
                return player.add_to_queue(match.group(1).strip())
            match = re.fullmatch(r"(?:shuffle music(?:\s+(on|off))?|music shuffle(?:\s+(on|off))?)", command, re.I)
            if match:
                setting = match.group(1)
                player.shuffle_enabled = (
                    setting.casefold() == "on"
                    if setting
                    else not player.shuffle_enabled
                )
                return f"Music shuffle {'enabled' if player.shuffle_enabled else 'disabled'}."
            match = re.fullmatch(r"(?:repeat music|music repeat)(?:\s+(off|all|one))?", command, re.I)
            if match:
                mode = (match.group(1) or "all").casefold()
                player.repeat_mode = mode
                return f"Music repeat set to {mode}."
            match = re.fullmatch(r"(?:set )?music volume(?: to)?\s+(\d{1,3})%?", command, re.I)
            if match:
                return player.set_volume(int(match.group(1)))
            match = re.fullmatch(r"(?:set )?music folder\s+(.+)", command, re.I)
            if match:
                folder = match.group(1).strip().strip("\"'")
                tracks = player.set_library(folder)
                return f"Music folder set to {player.music_directory}; found {len(tracks)} track(s)."
        except RuntimeError as error:
            self.logger.warning("Music playback is unavailable: %s", error)
            return f"Music playback unavailable: {error}"
        except Exception as error:
            self.logger.exception("Music command failed")
            return f"Music error: {error}"
        return None

    def process_command(self, text: str) -> bool:
        if not text:
            return False
        self.last_user_message = text
        self.conversation_history.append(f"User: {text}")
        text_lower = text.lower()
        # apply simple alias normalization
        norm = text_lower.strip()
        if norm in self.aliases:
            text_lower = self.aliases[norm]

        # slash commands
        if text_lower.startswith("/"):
            if text_lower == "/music" or text_lower.startswith("/music "):
                result = self._music_command(text[6:].strip() or "help")
                self.speak(result)
                return False
            if text_lower == "/pomodoro" or text_lower.startswith("/pomodoro "):
                match = re.fullmatch(r"/pomodoro(?:\s+(\d+))?", text_lower)
                if match is None:
                    self.speak("Usage: /pomodoro [minutes]")
                else:
                    minutes = int(match.group(1)) if match.group(1) else 25
                    self.start_pomodoro(minutes)
                return False
            if text_lower == "/timezone" or text_lower.startswith("/timezone "):
                timezone_name = text.split(maxsplit=1)[1].strip() if len(text.split()) > 1 else ""
                self.speak(
                    self.get_time_in_timezone(timezone_name)
                    if timezone_name
                    else "Usage: /timezone <IANA time zone or city>"
                )
                return False
            if text_lower.startswith("/coin"):
                self.flip_coin()
                return False
            if text_lower.startswith("/dice"):
                parts = text_lower.split()
                count = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
                sides = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 6
                self.roll_dice(count, sides)
                return False
            if text_lower.startswith("/random"):
                parts = text_lower.split()
                minimum = int(parts[1]) if len(parts) > 1 and parts[1].lstrip("-").isdigit() else 1
                maximum = int(parts[2]) if len(parts) > 2 and parts[2].lstrip("-").isdigit() else 100
                self.random_number(minimum, maximum)
                return False
            if text_lower.startswith("/stopwatch"):
                action = text_lower.split(maxsplit=1)[1].strip() if len(text_lower.split()) > 1 else "status"
                if action.startswith("start"):
                    self.start_stopwatch()
                elif action.startswith("stop"):
                    self.stop_stopwatch()
                else:
                    self.stopwatch_status()
                return False
            if text_lower.startswith("/history"):
                m = re.search(r"/history\s*(\d+)?", text_lower)
                n = int(m.group(1)) if m and m.group(1) else 10
                hist = self.conversation_history[-n:]
                if not hist:
                    self.speak("No conversation history.")
                else:
                    for line in hist:
                        self.speak(line)
                return False
            if text_lower.startswith("/clear"):
                self.conversation_history.clear()
                self.last_response = None
                self.speak("Conversation history cleared.")
                return False
            if text_lower.startswith("/help"):
                self.speak(
                    "Slash commands available: /history [n], /clear, /help, "
                    "/coin, /dice [count] [sides], /random [min] [max], "
                    "/stopwatch start|stop|status, "
                    "/music [player command], /pomodoro [minutes], /timezone <zone>, "
                    "/export [file], /voices, /set-voice <index>, /set-rate <number>, "
                    "/tts on|off, /summary [n], /verbose on|off, and /remind <minutes> <message>."
                )
                return False
            if text_lower.startswith("/export"):
                parts = text.split(None, 1)
                fname = parts[1].strip() if len(parts) > 1 else "conversation_export.txt"
                try:
                    with open(fname, "w", encoding="utf-8") as ef:
                        ef.write("\n".join(self.conversation_history))
                    self.speak(f"Conversation exported to {fname}")
                except Exception:
                    self.logger.exception("Failed to export conversation")
                    self.speak("I couldn't export the conversation.")
                return False
            if text_lower.startswith("/voices"):
                vlist = self.list_voices()
                if not vlist:
                    self.speak("No voices available.")
                else:
                    for v in vlist:
                        self.speak(v)
                return False
            if text_lower.startswith("/set-voice") or text_lower.startswith("set-voice"):
                parts = text.split(None, 1)
                if len(parts) < 2:
                    self.speak("Usage: /set-voice <index>")
                    return False
                try:
                    idx = int(parts[1].strip())
                    res = self.set_voice(idx)
                    self.speak(res)
                except Exception:
                    self.speak("Invalid voice index")
                return False
            if text_lower.startswith("/set-rate") or text_lower.startswith("set-rate"):
                parts = text.split(None, 1)
                if len(parts) < 2:
                    self.speak("Usage: /set-rate <number>")
                    return False
                try:
                    rate = int(parts[1].strip())
                    if self.engine:
                        self.engine.setProperty('rate', rate)
                        self.speak(f"Speech rate set to {rate}")
                    else:
                        self.speak("TTS engine not available.")
                except Exception:
                    self.speak("Invalid rate value")
                return False
            if text_lower.startswith("/tts"):
                # /tts on|off
                if "on" in text_lower or "true" in text_lower:
                    self.enable_tts = True
                    self.speak("Text to speech enabled.")
                elif "off" in text_lower or "false" in text_lower:
                    # say confirmation before disabling
                    self.speak("Text to speech disabled.")
                    self.enable_tts = False
                else:
                    self.speak("Usage: /tts on or /tts off")
                return False
            if text_lower.startswith("test"):
                self.speak("This is a text to speech test. If you hear this, TTS is working.")
                return False
            if text_lower.startswith("/summary"):
                # /summary [n]
                m = re.search(r"/summary\s*(\d+)?", text_lower)
                n = int(m.group(1)) if m and m.group(1) else 20
                items = self.conversation_history[-n:]
                if not items:
                    self.speak("No conversation to summarize.")
                    return False
                # naive summary: return last N messages concatenated and shortened
                joined = " ".join(items)
                summary = joined[:1000]
                if len(joined) > 1000:
                    summary += "..."
                self.speak("Here is a brief summary of recent conversation:")
                self.speak(summary)
                return False
            if text_lower.startswith("/verbose"):
                if "on" in text_lower or "true" in text_lower:
                    self.logger.setLevel(logging.DEBUG)
                    self.speak("Verbose logging enabled.")
                elif "off" in text_lower or "false" in text_lower:
                    self.logger.setLevel(logging.INFO)
                    self.speak("Verbose logging disabled.")
                else:
                    self.speak("Use /verbose on or /verbose off.")
                return False
            if text_lower.startswith("/remind"):
                # /remind 5 commit arson
                m = re.match(r"/remind\s+(\d+)\s+(.+)", text_lower)
                if m:
                    minutes = int(m.group(1))
                    msg = m.group(2).strip()
                    self.reminder_manager.add_reminder(minutes, msg)
                    try:
                        cur = []
                        now = time.time()
                        for fire_at, message in self.reminder_manager.reminders:
                            cur.append({"fire_at": fire_at, "message": message})
                        with open(self.reminders_file, "w", encoding="utf-8") as rf:
                            json.dump(cur, rf, ensure_ascii=False, indent=2)
                    except Exception:
                        self.logger.exception("Failed to persist reminders")
                    self.speak(f"Reminder set for {minutes} minutes from now: {msg}")
                else:
                    self.speak("Usage: /remind <minutes> <message>")
                return False

        music_response = self._music_command(text)
        if music_response is not None:
            self.speak(music_response)
            return False

        task_response = self._task_command(text)
        if task_response is not None:
            self.speak(task_response)
            return False

        match = re.fullmatch(r"set my birthday to\s+(.+)", text.strip(), re.I)
        if match:
            self.speak(self.set_birthday(match.group(1)))
            return False

        match = re.fullmatch(
            r"(?:"
            r"days?\s+until"
            r"|how\s+long\s+(?:is\s+it\s+)?until"
            r"|how\s+many\s+days\s+(?:(?:are|is)\s+)?(?:(?:left|remaining)\s+)?until"
            r"|how\s+far\s+away\s+is"
            r"|what(?:'s| is)\s+the\s+countdown\s+to"
            r")\s+(.+?)[?.!]?",
            text.strip(),
            re.I,
        )
        if match:
            target_text = match.group(1).strip()
            event_response = self.days_until_named_event(target_text)
            self.speak(event_response or self.days_until(target_text))
            return False

        match = re.fullmatch(
            r"(?:calculate\s+)?tip(?:\s+on)?\s+\$?(\d+(?:\.\d{1,2})?)"
            r"\s*(?:at\s*)?(\d+(?:\.\d+)?)%",
            text.strip(),
            re.I,
        )
        if match:
            self.speak(self.calculate_tip(float(match.group(1)), float(match.group(2))))
            return False

        match = re.fullmatch(r"count words in\s+(.+)", text.strip(), re.I)
        if match:
            self.speak(self.count_text(match.group(1), "words"))
            return False

        match = re.fullmatch(r"count characters in\s+(.+)", text.strip(), re.I)
        if match:
            self.speak(self.count_text(match.group(1), "characters"))
            return False

        match = re.fullmatch(r"(uppercase|lowercase|title case)\s+(.+)", text.strip(), re.I)
        if match:
            mode = match.group(1).casefold()
            self.speak(self.convert_text_case(match.group(2), mode))
            return False

        if text_lower.strip() == "help":
            cmds = [
                "hello/hi", "how are you", "time", "date", "news/headlines", "calculate <expr>",
                "tell me a joke", "tell me a fact", "remind me in <n> minutes to <task>",
                "list reminders", "search wikipedia for <query>", "weather in <city>",
                "translate <text> to <lang>", "traffic from <origin> to <destination>",
                "set timer for <n> seconds/minutes", "convert <amount> <FROM> to <TO>",
                "take note <text>", "list notes", "delete note <id>", "define <word>",
                "flip a coin", "roll <n> dice", "pick a random number from <min> to <max>",
                "start/stop/check stopwatch", "play/pause/resume/stop music",
                "search music for <title>", "add music link <URL> as <title>",
                "next/previous song", "shuffle/repeat music", "favorite song",
                "save/play playlist <name>", "start pomodoro for <minutes>",
                "convert <amount> <unit> to <unit>", "time in <time zone>",
                "add/list/complete/delete task",
                "days until or how long until <date>",
                "countdown to holidays or my birthday", "set my birthday to <month day>",
                "search notes/tasks for <keyword>",
                "weather forecast for the next <2-7> days in <city>",
                "tip <amount> at <percentage>%", "count words/characters in <text>",
                "uppercase/lowercase/title case <text>",
                "goodbye"
            ]
            self.speak("Available commands: " + ", ".join(cmds))
            return False

        if re.search(r"\b(?:hello|hi|hey|sup|greetings)\b", text_lower):
            self.speak("Hello!")
        elif "how are you" in text_lower:
            self.speak("I'm doing well, thank you for asking!")
        elif "meow" in text_lower:
            self.speak("Are you a cat? What the sigma, I like cats.")
        elif "what is your name" in text_lower or "who are you" in text_lower:
            self.speak("I am Forte")
        elif "thanks" in text_lower:
            self.speak("You're welcome!")
        elif "six seven" in text_lower:
            self.speak("Six seven!")
        elif "67" in text_lower:
            self.speak("Six seven!")
        elif "will you be my friend" in text_lower:
            self.speak("Of course!")
        elif "want to be friends" in text_lower:
            self.speak("Of course!")
        elif "who created you" in text_lower:
            self.speak("Joel Gallagher created me!")
        elif "who made you" in text_lower:
            self.speak("Joel Gallagher made me!")
        elif "what can you do" in text_lower:
            self.speak(
                "I can tell jokes and facts, read the news, check the weather, tell you the date "
                "or time in a time zone, calculate, convert units, run Pomodoro timers, set timers "
                "and reminders, save notes, define words, translate, check traffic, search "
                "Wikipedia, play local or linked music, manage tasks, count and change text, "
                "search saved notes and tasks, forecast weather for several days, calculate tips, "
                "and count down to dates and holidays. Ask 'how long until January 1, 2027' "
                "or say 'days until 2027-01-01'. Say help to hear the command list."
            )
        elif "what is an asteroid" in text_lower:
            self.speak("Asteroids are small rocky bodies that orbit the Sun. There are millions of them in space.")
        elif "what are asteroids" in text_lower:
            self.speak("Asteroids are small rocky bodies that orbit the Sun. There are millions of them in space.")
        elif "what is mercury" in text_lower:
            self.speak("Mercury is the closest planet to the Sun and the smallest planet in the solar system. It is about as wide as the Atlantic Ocean.")
        elif "what is venus" in text_lower:
            self.speak("Venus is the second planet from the Sun. Is is about the same size as Earth and it is made from similar materials.")
        elif "what is mars" in text_lower:
            self.speak("Mars is the fourth planet from the Sun. It is red and about half the size of the Earth.")
        elif "what is jupiter" in text_lower:
            self.speak("Jupiter is the fifth planet from the Sun. It is over a thousand times the size of Earth.")
        elif "what is saturn" in text_lower:
            self.speak("Saturn is the sixth planet from the Sun. It is surrounded by a system of rings that extend thousands of miles from the planet.")
        elif "what is uranus" in text_lower:
            self.speak("Uranus is the seventh planet from the Sun. The methane in its atmosphere gives it a blue color.")
        elif "when is christmas" in text_lower:
            self.speak("Christmas is on December 25.")
        elif "when is valentines day" in text_lower:
            self.speak("Valentines Day is on February 14.")
        elif "when is halloween" in text_lower:
            self.speak("Halloween is on October 31.")
        elif "what is hack club" in text_lower:
            self.speak("Hack Club is a nonprofit and community of high school hackers from around the world.")
        elif "goodbye" in text_lower:
            self.speak("Goodbye! Have a great day!")
            return True
        elif re.search(r"\btime(?: is it)? in\b", text_lower):
            match = re.search(r"\btime(?: is it)? in\s+(.+?)[?.!]?$", text, re.I)
            if match:
                self.speak(self.get_time_in_timezone(match.group(1).strip()))
            else:
                self.speak("Please name a time zone, like Europe/Paris or Tokyo.")
        elif re.search(r"\btime\b", text_lower):
            current_time = time.strftime("%I:%M %p").lstrip("0")
            self.speak(f"The time is {current_time}")
        elif re.search(r"\b(?:date|day is it)\b", text_lower):
            current_date = time.strftime("%A, %B %d, %Y").replace(" 0", " ")
            self.speak(f"Today is {current_date}.")
        elif "flip a coin" in text_lower or text_lower.strip() == "coin flip":
            self.flip_coin()
        elif re.search(r"\b(?:roll|dice)\b", text_lower):
            dice_match = re.search(r"(\d+)\s*(?:dice|d6|sided)", text_lower)
            count_match = re.search(r"roll\s+(\d+)\s+d(?:ice)?", text_lower)
            if count_match:
                count = int(count_match.group(1))
            else:
                count = int(dice_match.group(1)) if dice_match and "dice" in dice_match.group(0) else 1
            sides_match = re.search(r"d(\d+)\b", text_lower)
            sides = int(sides_match.group(1)) if sides_match else 6
            self.roll_dice(count, sides)
        elif "random number" in text_lower or "random between" in text_lower:
            bounds = re.findall(r"-?\d+", text_lower)
            minimum = int(bounds[0]) if bounds else 1
            maximum = int(bounds[1]) if len(bounds) > 1 else 100
            self.random_number(minimum, maximum)
        elif "stopwatch" in text_lower:
            if "start" in text_lower:
                self.start_stopwatch()
            elif "stop" in text_lower:
                self.stop_stopwatch()
            else:
                self.stopwatch_status()
        elif re.search(r"\b(?:news|headlines)\b", text_lower):
            self.get_latest_news()
        elif "calculate" in text_lower:
            result = self.calculate(text)
            self.speak(result)
        elif "tell me a joke" in text_lower or "joke" == text_lower.strip():
            # support "tell me a joke about python" or "tell me a python joke"
            m = re.search(r"joke(?: about)?\s+([A-Za-z]+)", text_lower)
            if m:
                cat = m.group(1)
                self.speak(self.joke_generator.get_random_joke(category=cat))
            else:
                # check patterns like 'tell me a python joke'
                m2 = re.search(r"tell me a\s+([A-Za-z]+)\s+joke", text_lower)
                if m2:
                    cat = m2.group(1)
                    self.speak(self.joke_generator.get_random_joke(category=cat))
                else:
                    self.speak(self.joke_generator.get_random_joke())
        elif "tell me a fact" in text_lower:
            self.speak(self.fact_generator.get_random_fact())
        elif "remind me" in text_lower:
            try:
                match = re.search(r"remind me in (\d+) minute[s]? to (.+)", text_lower)
                if match:
                    duration = int(match.group(1))
                    message = match.group(2)
                    self.set_reminder(duration, message)
                    self.speak(f"I'll remind you to {message} in {duration} minutes")
                else:
                    self.speak("Sorry, I couldn't understand that reminder command.")
            except Exception:
                self.speak("Sorry, I couldn't understand that reminder command.")
        elif "list reminders" in text_lower:
            items = self.reminder_manager.list_reminders()
            if not items:
                self.speak("You have no reminders.")
            else:
                for it in items:
                    self.speak(it)
        elif "search wikipedia" in text_lower:
            if "for" in text_lower:
                query = text_lower.split("for", 1)[1].strip()
            else:
                query = text_lower.replace("search wikipedia", "").strip()
            self.search_wikipedia(query)
        elif "weather" in text_lower or re.search(r"\bforecast\b", text_lower):
            forecast_match = re.search(
                r"\b(?:next\s+)?(\d+)\s*(?:-day|days?)\b",
                text_lower,
            )
            forecast_requested = (
                bool(re.search(r"\bforecast\b", text_lower))
                or forecast_match is not None
            )
            forecast_days = int(forecast_match.group(1)) if forecast_match else (
                3 if forecast_requested else 1
            )
            if forecast_requested and not 2 <= forecast_days <= 7:
                self.speak("Choose a multi-day forecast length from 2 to 7 days.")
                return False
            city_match = re.search(
                r"\b(?:weather(?:\s+forecast)?|forecast)\b"
                r"(?:\s+for\s+(?:the\s+)?(?:next\s+)?\d+\s+days?)?"
                r"\s+(?:in|for)\s+(.+)$",
                text,
                re.I,
            )
            city = city_match.group(1).strip().rstrip(" ?.!,") if city_match else None
            if city:
                city = re.sub(
                    r"\s+(?:for\s+)?(?:the\s+)?(?:next\s+)?\d+\s+days?$",
                    "",
                    city,
                    flags=re.I,
                ).strip()
            self.get_weather(
                city=city,
                forecast_days=forecast_days if forecast_requested else 1,
            )
        elif "pomodoro" in text_lower:
            match = re.search(r"(?:for\s+)?(\d+)\s*minutes?", text_lower)
            minutes = int(match.group(1)) if match else 25
            self.start_pomodoro(minutes)
        elif text_lower.startswith("set timer") or "timer for" in text_lower:
            m = re.search(r"(\d+)\s*(second|seconds|minute|minutes)", text_lower)
            if m:
                val = int(m.group(1))
                unit = m.group(2)
                seconds = val * 60 if unit.startswith("minute") else val
                msg_m = re.search(r"\bto\s+(.+)$", text, re.I)
                msg = msg_m.group(1).strip() if msg_m else "Timer finished"
                self.set_timer(seconds, msg)
                self.speak(f"Timer set for {val} {unit}.")
            else:
                self.speak("Please specify a duration like 'set timer for 10 seconds'.")
        elif text_lower.strip() in ("repeat", "say that again", "what did you say"):
            if self.last_response:
                self.speak(self.last_response)
            else:
                self.speak("I don't have anything to repeat.")
        elif "another joke" in text_lower or "more jokes" in text_lower:
            self.speak(self.joke_generator.get_random_joke())
        elif text_lower.startswith("convert") or (" to " in text_lower and any(c.isdigit() for c in text_lower)):
            unit_result = self.convert_units(text) if text_lower.startswith("convert") else None
            if unit_result is not None:
                self.speak(unit_result)
            else:
                m = re.search(r"(\d+(?:\.\d+)?)\s*([A-Za-z]{3})\s+to\s+([A-Za-z]{3})", text)
                if not m:
                    m = re.search(r"convert\s+(\d+(?:\.\d+)?)\s*([A-Za-z]{3})\s+to\s+([A-Za-z]{3})", text, re.I)
                if m:
                    amount = float(m.group(1))
                    frm = m.group(2)
                    to = m.group(3)
                    self.convert_currency(amount, frm, to)
                else:
                    self.speak(
                        "Please use 'convert 10 USD to EUR' for currency or "
                        "'convert 5 km to miles' for units."
                    )
        elif text_lower.startswith("translate"):
            m = re.search(r"translate\s+(.+)\s+to\s+([a-zA-Z-]+)$", text, re.I)
            if m:
                phrase = m.group(1).strip()
                lang = m.group(2).strip()
                self.translate_text(phrase, lang)
            else:
                m2 = re.search(r"translate to\s+([a-zA-Z-]+)\s+(.+)$", text, re.I)
                if m2:
                    lang = m2.group(1).strip()
                    phrase = m2.group(2).strip()
                    self.translate_text(phrase, lang)
                else:
                    self.speak("Please provide text and a target language code, e.g. 'translate hello to es'.")
        elif "traffic" in text_lower and "from" in text_lower and "to" in text_lower:
            m = re.search(r"traffic from (.+) to (.+)", text_lower)
            if m:
                origin = m.group(1).strip()
                destination = m.group(2).strip()
                self.get_traffic(origin, destination)
            else:
                self.speak("Please say 'traffic from <origin> to <destination>'.")
        elif (
            match := re.fullmatch(
                r"(?:search|find)\s+notes?\s+(?:for|about)\s+(.+)",
                text.strip(),
                re.I,
            )
        ):
            self.speak(self.search_notes(match.group(1)))
        elif text_lower.startswith("take note") or text_lower.startswith("save note") or text_lower.startswith("note:"):
            m = re.search(r"(?:take note|save note|note:)\s*(.+)", text, re.I)
            if m:
                note_text = m.group(1).strip()
                self.add_note(note_text)
            else:
                self.speak("Please provide note text, e.g. 'take note buy milk'.")
        elif "list notes" in text_lower:
            self.list_notes()
        elif text_lower.startswith("delete note"):
            m = re.search(r"delete note\s+(\d+)", text_lower)
            if m:
                nid = m.group(1)
                self.delete_note(nid)
            else:
                self.speak("Please give the numeric id of the note to delete.")
        elif text_lower.startswith("define "):
            m = re.search(r"define\s+([A-Za-z-]+)", text_lower)
            if m:
                word = m.group(1)
                self.define_word(word)
            else:
                self.speak("Please say 'define <word>'.")
        else:
            self.speak("Sorry, I didn't understand that command.")
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Forte - a small speech assistant")
    parser.add_argument("--no-welcome", action="store_true", help="Do not play the welcome message on start")
    parser.add_argument("--allow-apps", action="store_true", help="Allow the assistant to open applications (opt-in)")
    parser.add_argument("--allow-volume", action="store_true", help="Allow the assistant to change system volume (opt-in)")
    parser.add_argument("--no-tts", action="store_true", help="Disable text-to-speech output")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    assistant = SpeechAssistant()
    # apply explicit safety opt-ins
    assistant.allow_apps = bool(getattr(args, "allow_apps", False))
    assistant.allow_volume = bool(getattr(args, "allow_volume", False))
    if not getattr(assistant, "_mic_available", False):
        assistant.enable_tts = False
    if args.no_tts:
        assistant.enable_tts = False

    def listen_and_process():
        if not getattr(assistant, "_mic_available", False):
            while True:
                try:
                    text = input("> ")
                except EOFError:
                    break
                if text and assistant.process_command(text):
                    break
            return

        # Use a queue to accept both microphone and keyboard inputs concurrently.
        q: "queue.Queue[str]" = queue.Queue()
        running = threading.Event()
        running.set()

        def mic_worker():
            # Continuously listen via microphone and enqueue results.
            try:
                while running.is_set():
                    try:
                        text = assistant.listen()
                    except OSError:
                        # Microphone unavailable; stop mic worker and inform user.
                        assistant.speak("Microphone not available; you can type commands instead.")
                        break
                    if text:
                        q.put(text)
            except Exception:
                assistant.logger.exception("microphone worker crashed")

        def keyboard_worker():
            # Read blocking keyboard input in separate thread so main loop remains responsive.
            try:
                while running.is_set():
                    try:
                        text = input("> ")
                    except (EOFError, KeyboardInterrupt):
                        running.clear()
                        q.put("__EXIT__")
                        break
                    if not text:
                        continue
                    q.put(text)
            except Exception:
                assistant.logger.exception("keyboard worker crashed")

        mic_t = None
        key_t = threading.Thread(target=keyboard_worker, daemon=True)
        key_t.start()
        mic_t = threading.Thread(target=mic_worker, daemon=True)
        mic_t.start()

        try:
            while running.is_set():
                try:
                    item = q.get(timeout=0.5)
                except queue.Empty:
                    continue
                if item is None:
                    continue
                if item == "__EXIT__":
                    assistant.speak("Goodbye!")
                    break
                text = item
                should_exit = assistant.process_command(text)
                if should_exit:
                    running.clear()
                    break
        finally:
            running.clear()
            try:
                if mic_t:
                    mic_t.join(timeout=0.5)
                # keyboard thread may be blocked on input(); we won't force-join it
            except Exception:
                pass

    try:
        # Always run in listening mode by default. Use --no-welcome to silence greeting.
        if not getattr(args, "no_welcome", False):
            assistant.speak("Hello! Say 'help' for commands.")
        # run in main thread so TTS/speaking syncs with listening
        listen_and_process()
    except KeyboardInterrupt:
        logging.info("Exiting...")
        sys.exit(0)
    finally:
        music_player = getattr(assistant, "music_player", None)
        if music_player is not None:
            music_player.close()


if __name__ == "__main__":
    main()
