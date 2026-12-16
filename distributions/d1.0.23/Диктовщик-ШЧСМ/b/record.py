#!/usr/bin/env python3
"""
record.py — стартует при первом нажатии F5 (через Hammerspoon).

Записывает микрофон до получения SIGTERM. Сохраняет в
в закрытую папку пользователя. Дальше Hammerspoon стопает этот процесс
вторым нажатием F5 и запускает src/transcribe.py — который сам решит,
зовать Whisper или нет (через VAD).
"""

import os
import fcntl
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

import numpy as np
import scipy.io.wavfile as wavfile
import sounddevice as sd

# ── ПРАВА НА ВСЁ, ЧТО СОЗДАЁТ ЭТОТ ПРОЦЕСС ──────────────────────────────────
# umask пользователя 022 → любой созданный файл получает 644, читаемый всеми
# на машине. Здесь проходит ГОЛОС и его расшифровка, поэтому ставим 077: файлы
# рождаются сразу 600, каталоги 700.
#
# Почему umask, а не chmod по местам: chmod закрывает перечень, umask — класс.
# 09.09 перечень уже подводил дважды: права лога терялись при ротации (новый
# файл создавался после chmod), а wav в /tmp с голосом не попал вообще ни в
# одну перепись — и лежал 644.
# chmod ниже по коду всё равно оставлен там, где файл может быть создан не нами
# (os.replace переносит права исходного файла) — umask и chmod тут не спорят.
os.umask(0o077)


SAMPLE_RATE = 16000
PRIVATE=Path.home()/".dictation-tool"/"private"
AUDIO_FILE = str(PRIVATE/"dictation-audio.wav")
# Пишем wav ВО ВРЕМЕННЫЙ файл + os.replace (атомарный rename в том же fs).
# Находка Kauśala 30.08: transcribe.py ждёт exists(), а существование ≠
# дописанность — цикл ожидания мог поймать файл посреди записи и упасть
# в «ERROR reading WAV» ровно там, где диктовку лечим. После rename файл
# появляется только ЦЕЛИКОМ.
AUDIO_TMP = AUDIO_FILE + ".part"


def write_wav_atomic(audio) -> None:
    if (PRIVATE/"cancel").exists(): return
    wavfile.write(AUDIO_TMP, SAMPLE_RATE, audio)
    os.replace(AUDIO_TMP, AUDIO_FILE)


LOG_FILE = str(PRIVATE/"record.log")


def log(msg: str) -> None:
    with open(LOG_FILE, "a") as f:
        f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")


def beep(sound: str) -> None:
    subprocess.Popen(
        ["afplay", f"/System/Library/Sounds/{sound}.aiff"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


audio_buf: list[np.ndarray] = []
recording = True
callback_count = 0


def callback(indata, frames, t, status):  # noqa: D401
    global callback_count
    callback_count += 1
    if status:
        log(f"callback status: {status}")
    if recording:
        audio_buf.append(indata.copy())


def _emergency_flush_and_exit() -> None:
    """Сторож штатного выхода. Если через 2с после SIGTERM процесс всё ещё жив —
    закрытие InputStream зависло в C-коде PortAudio (класс 16.08/29.08: «opened»
    без «closed», wav не дописан, диктовка ПОТЕРЯНА, ложный алерт «микрофон
    занят»). Тогда пишем wav сами из уже накопленного буфера и выходим жёстко:
    продиктованное слово важнее аккуратного закрытия аудиопотока.
    При штатном выходе daemon-поток умирает вместе с процессом — не срабатывает."""
    try:
        if audio_buf:
            audio = np.concatenate(audio_buf, axis=0)
            write_wav_atomic(audio)
            log(f"emergency flush: wrote wav {len(audio)/SAMPLE_RATE:.1f}s (штатный выход завис)")
    except Exception as exc:
        log(f"emergency flush error: {exc}")
    os._exit(0)


_guard_started = False


def stop_handler(sig, frame):  # noqa: D401
    global recording, _guard_started
    recording = False
    # Один сторож на процесс (находка Kauśala 30.08): повторный SIGTERM
    # заводил бы второй Timer — безвредно, но незачем.
    if _guard_started:
        return
    _guard_started = True
    guard = threading.Timer(2.0, _emergency_flush_and_exit)
    guard.daemon = True
    guard.start()


signal.signal(signal.SIGTERM, stop_handler)
signal.signal(signal.SIGINT, stop_handler)


def main() -> int:
    lock = (PRIVATE/"record.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        return 2
    Path(AUDIO_FILE).unlink(missing_ok=True)
    log("record started")
    # Огрызок .part от зомби, прибитого SIGKILL'ом посреди атомарной записи
    # (находка Kauśala 30.08): начинаем новую запись с чистого листа.
    try:
        os.unlink(AUDIO_TMP)
    except FileNotFoundError:
        pass
    except Exception as exc:
        log(f"part-cleanup warn: {exc}")
    try:
        log(f"default input: {sd.default.device}")
        log("input present")
    except Exception as exc:
        log(f"device query error: {exc}")

    beep("Pop")
    print("[🎙] Запись... жди второго нажатия F5", flush=True)

    try:
        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            callback=callback,
        ):
            log("InputStream opened")
            while recording:
                if os.getppid()==1 or (PRIVATE/"cancel").exists():
                    return 2
                time.sleep(0.02)
        log(f"InputStream closed. callback_count={callback_count}, buf_len={len(audio_buf)}")
    except Exception as exc:
        log(f"InputStream error: {type(exc).__name__}: {exc}")
        raise

    if audio_buf:
        audio = np.concatenate(audio_buf, axis=0)
        write_wav_atomic(audio)
        duration = len(audio) / SAMPLE_RATE
        print(f"[✓] Аудио сохранено ({duration:.1f}с)", flush=True)
        log(f"wrote wav: {duration:.1f}s")
    else:
        print("[!] Буфер пуст", flush=True)
        log("buf empty — no audio captured")

    return 0


if __name__ == "__main__":
    sys.exit(main())
