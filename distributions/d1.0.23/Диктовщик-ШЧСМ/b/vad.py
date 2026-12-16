"""
VAD (Voice Activity Detection) — два уровня проверки наличия голоса.

Цель: ответить на вопрос «вообще была ли в записи речь?» ДО запуска whisper.
Если речи нет (тишина / шум вентилятора / случайное нажатие F5) — мы не гоняем
whisper.cpp (всё локально, без сети). Это:
  1. Экономит время и CPU (не запускаем модель на пустом входе)
  2. Закрывает баг галлюцинаций (Whisper на тишине повторяет prompt)

Два уровня:
  • RMS-check — чисто математическая громкость (Root Mean Square). Очень
    дешёвый, отсекает «совсем тишина» и «микрофон не подключился».
  • webrtcvad — обёртка над WebRTC voice activity detector от Google.
    Различает речь от не-речи (шум, музыка, шорох). Если хотя бы N кадров
    из M подряд = «речь» — считаем, что голос есть.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np


# ─── Параметры (настраиваемые) ────────────────────────────────────────────────

# Уровень громкости ниже которого считаем «совсем тишина»
# (int16 max = 32767, RMS обычной речи ~1500-5000, шум ~50-300)
RMS_THRESHOLD = 350

# Минимальная длительность реальной речи в секундах
MIN_VOICE_DURATION_SEC = 0.8

# Минимальная общая длительность записи в секундах
# (короче — точно false positive нажатия F5)
MIN_TOTAL_DURATION_SEC = 0.5

# webrtcvad aggressiveness: 0..3, выше = строже отсечение не-речи
# 3 = максимум: отсекаем фоновый шум, тиктак, вентилятор, шорохи.
VAD_AGGRESSIVENESS = 3

# ⚠️ ЧТО ЭТОТ ДЕТЕКТОР УМЕЕТ И ЧЕГО НЕ УМЕЕТ — измерено 09.09.2026, не предположение.
#
# webrtcvad отделяет ЗВУК ОТ ТИШИНЫ, но НЕ речь от неречевого звука. Опыт на
# заведомо неречевом материале той же громкости, все четыре уровня строгости:
#     белый шум ....... 100% «речи»   (0,1,2,3 — одинаково)
#     чистый тон 440 Гц 100% «речи»
#     киртан из лекции  100% «речи»
#     ЖИВАЯ РЕЧЬ ........ 72–89%      ← меньше, потому что в речи есть паузы
#
# Отсюда два следствия, важных для разбора сбоев:
#   1. Порог по доле речи от шума НЕ защищает: непрерывный шум проходит ЛЕГЧЕ
#      живой речи. Защита здесь одна — порог громкости (RMS), он отсекает тишину.
#   2. Доля ровно 100% на длинной записи — признак НЕПРЕРЫВНОГО звука, а не речи.
#      Для сравнения, живые диктовки владельца дают 35%, 49%, 65% (из журнала).
#      Это наблюдение, а не правило: выборка мала, порога по нему не ставим.
#
# Библиотеку не меняем: она из телефонии, где задача — отделить голос от паузы,
# и с этой задачей справляется. Знать её границу важнее, чем заменять.


# webrtcvad работает на фиксированных длинах кадра: 10/20/30 ms
VAD_FRAME_MS = 30

# Минимальная доля кадров с речью от общего числа кадров (для длинных записей)
VAD_MIN_VOICE_RATIO = 0.15

# Для коротких записей (< SHORT_RECORDING_SEC) применяем строгий ratio,
# потому что 1-2 сек тишины + случайный шум — типичный сценарий «нажал F5
# и сразу отпустил». Whisper на таком input склонен галлюцинировать
# прославления ачарьев и YouTube-фразы.
SHORT_RECORDING_SEC = 1.5
VAD_MIN_VOICE_RATIO_SHORT = 0.35


# ─── Результат ────────────────────────────────────────────────────────────────

@dataclass
class VADResult:
    has_voice: bool
    reason: str  # человеко-читаемая причина решения
    rms_max: int
    duration_sec: float
    voice_ratio: float  # доля кадров с речью (0..1)


# ─── Основная функция ────────────────────────────────────────────────────────

def check_voice(audio_int16: np.ndarray, sample_rate: int = 16000) -> VADResult:
    """
    Проверяет наличие голоса в моно-аудио (int16 numpy array).

    Возвращает VADResult с has_voice=True/False и человеко-читаемой причиной.
    Если has_voice=False — Whisper можно НЕ вызывать.
    """
    # Гарантируем 1D массив
    audio = np.asarray(audio_int16).flatten().astype(np.int16)

    duration = len(audio) / sample_rate

    # Уровень 0: вообще что-то было записано?
    if duration < MIN_TOTAL_DURATION_SEC:
        return VADResult(
            has_voice=False,
            reason=f"запись слишком короткая ({duration:.2f}s < {MIN_TOTAL_DURATION_SEC}s)",
            rms_max=0,
            duration_sec=duration,
            voice_ratio=0.0,
        )

    # Уровень 1: RMS — есть ли вообще звук громче порога?
    # Делим аудио на 100мс окна, берём RMS каждого, ищем максимум.
    window_size = sample_rate // 10  # 100ms
    if len(audio) >= window_size:
        windows = audio[: len(audio) - len(audio) % window_size].reshape(-1, window_size)
        rms_per_window = np.sqrt(np.mean(windows.astype(np.float64) ** 2, axis=1))
        rms_max = int(rms_per_window.max())
    else:
        rms_max = int(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))

    if rms_max < RMS_THRESHOLD:
        return VADResult(
            has_voice=False,
            reason=f"уровень громкости слишком низкий (RMS_max={rms_max} < {RMS_THRESHOLD})",
            rms_max=rms_max,
            duration_sec=duration,
            voice_ratio=0.0,
        )

    # Уровень 2: webrtcvad — отделяет речь от шума
    voice_ratio = _voice_frame_ratio(audio, sample_rate)
    voice_duration = voice_ratio * duration

    if voice_duration < MIN_VOICE_DURATION_SEC:
        return VADResult(
            has_voice=False,
            reason=(
                f"голоса меньше минимума ({voice_duration:.2f}s голоса при "
                f"длительности {duration:.2f}s, ratio={voice_ratio:.2%})"
            ),
            rms_max=rms_max,
            duration_sec=duration,
            voice_ratio=voice_ratio,
        )

    # Для коротких записей — строже. Случайное нажатие F5 на 1-2 сек обычно
    # содержит немного шумовых кадров которые webrtcvad может маркировать
    # как речь. Требуем явно больше voice-кадров чтобы пропустить.
    effective_min_ratio = (
        VAD_MIN_VOICE_RATIO_SHORT if duration < SHORT_RECORDING_SEC else VAD_MIN_VOICE_RATIO
    )
    if voice_ratio < effective_min_ratio:
        return VADResult(
            has_voice=False,
            reason=(
                f"доля кадров с речью слишком мала ({voice_ratio:.2%} < "
                f"{effective_min_ratio:.0%}, длительность {duration:.2f}s)"
            ),
            rms_max=rms_max,
            duration_sec=duration,
            voice_ratio=voice_ratio,
        )

    return VADResult(
        has_voice=True,
        reason=f"голос обнаружен ({voice_duration:.2f}s речи, ratio={voice_ratio:.2%})",
        rms_max=rms_max,
        duration_sec=duration,
        voice_ratio=voice_ratio,
    )


# ─── Внутренняя функция: webrtcvad ────────────────────────────────────────────

def _voice_frame_ratio(audio_int16: np.ndarray, sample_rate: int) -> float:
    """Возвращает долю фреймов, помеченных webrtcvad как речь."""
    try:
        import webrtcvad
    except ImportError:
        # Если webrtcvad не установлен — делаем fallback на пропуск этого уровня
        # (RMS-check уже отсек совсем тишину; будем считать что голос есть)
        return 1.0

    vad = webrtcvad.Vad(VAD_AGGRESSIVENESS)
    frame_size = int(sample_rate * VAD_FRAME_MS / 1000)
    if frame_size == 0:
        return 0.0

    audio = np.asarray(audio_int16).flatten().astype(np.int16)
    n_frames = len(audio) // frame_size
    if n_frames == 0:
        return 0.0

    voiced = 0
    for i in range(n_frames):
        frame = audio[i * frame_size : (i + 1) * frame_size].tobytes()
        try:
            if vad.is_speech(frame, sample_rate):
                voiced += 1
        except Exception:
            # webrtcvad строго к sample_rate — поддерживает только
            # 8000/16000/32000/48000 Hz. Если что-то не то — считаем голосом
            # чтобы не блокировать легитимную запись
            return 1.0

    return voiced / n_frames


def trim_trailing_silence(
    audio_int16: np.ndarray,
    sample_rate: int = 16000,
    keep_tail_sec: float = 0.4,
    threshold: int = RMS_THRESHOLD,
) -> np.ndarray:
    """Обрезает ХВОСТОВУЮ тишину записи (начало не трогает).

    Зачем (observed 30.08): whisper на тишине в конце ДОРИСОВЫВАЕТ выдумку —
    титры («Редактор субтитров А.Семкин»), эхо промпта («Кришна.») и
    разговорные филлеры («Нет, ну, может, и много далее уже») — воспроизведено
    на шуме+тишине с боевым промптом. Тишина в хвосте = приглашение дорисовать;
    убираем приглашение, а не гоняемся за каждой фразой блоклистом.

    Режем всё после ПОСЛЕДНЕГО громкого 100мс-окна + keep_tail_sec запаса,
    чтобы не съесть тихое окончание последнего слова. Полностью тихая запись
    возвращается как есть — её судьбу решает check_voice.
    """
    window = sample_rate // 10
    n = len(audio_int16) - len(audio_int16) % window
    if n < window:
        return audio_int16
    wins = audio_int16[:n].reshape(-1, window)
    rms = np.sqrt(np.mean(wins.astype(np.float64) ** 2, axis=1))
    loud = np.nonzero(rms >= threshold)[0]
    if len(loud) == 0:
        return audio_int16
    end = min(len(audio_int16), (loud[-1] + 1) * window + int(keep_tail_sec * sample_rate))
    return audio_int16[:end]
