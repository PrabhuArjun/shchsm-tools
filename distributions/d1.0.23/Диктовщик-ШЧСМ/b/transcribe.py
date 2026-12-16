#!/usr/bin/env python3
"""
Транскрибирует запись в закрытой папке и печатает результат в stdout.
Hammerspoon читает stdout и вставляет в курсор.

Pipeline:
  1. Загрузить WAV
  2. VAD pre-check — если нет голоса, выйти молча (exit 0, пустой stdout)
  3. Загрузить ~/.dictation-tool/glossary.txt → склеить в --prompt
  4. Вызвать ЛОКАЛЬНЫЙ whisper.cpp (whisper-cli) — офлайн, приватно, без API-ключа
  5. Post-filter known hallucinations — если попало, выйти молча
  6. Напечатать чистый текст в stdout

Все логи — в stderr (Hammerspoon видит, но не вставляет).
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import subprocess

import numpy as np
import scipy.io.wavfile as wavfile

# Локальные импорты (src/ в PYTHONPATH через scripts/setup.sh)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from anti_hallucination import (is_hallucination, strip_tail_artifacts,
                                detect_repetition_loop)
from vad import check_voice, trim_trailing_silence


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


# ─── Параметры ───────────────────────────────────────────────────────────────

REPO_ROOT = Path(__file__).resolve().parent.parent
AUDIO_FILE = Path.home()/".dictation-tool"/"private"/"dictation-audio.wav"
# сколько дней держать задержанное фильтром (там надиктованное — не копим бессрочно)
SAVE_KEEP_DAYS = 14
# Хранение УДАЧНЫХ диктовок (запись + текст). Включается НАЛИЧИЕМ файла-переключателя,
# а не правкой кода: живая установка обязана посимвольно совпадать с раздаваемым
# пакетом (гейт 16), а речь преданных хранить по умолчанию мы не вправе.
KEEP_RECORDINGS_DAYS = 3
KEEP_RECORDINGS_FLAG = Path.home() / ".dictation-tool" / "хранить-записи"
GLOSSARY = Path.home() / ".dictation-tool" / "glossary.txt"
# Пост-коррекция — ТОЛЬКО для диктовки преданного (его личный текст).
# ⛔ НЕ применяется к расшифровке ЛЕКЦИЙ (модуль A): канон-решение avadhuta
#    (20.07.2026) — машина НЕ правит слово Гуру, там только вычитка Дживаны.
CORRECTIONS = Path.home() / ".dictation-tool" / "corrections.txt"
# Локальный whisper.cpp (приватность-гейт: голос никуда не уходит). Пути ПАКЕТА —
# НЕ ~/.whisper-voice (транскрайбер лекций avadhuta: не завязываемся/не трогаем).
WHISPER_BIN = os.getenv("DICTATION_WHISPER_BIN", "whisper-cli")
# Модель бандла = large-v3-turbo (решение dev-coord 18.07): эмпирически ≫ base на
# именах парампары, ~1.6ГБ (один download при установке), turbo = быстрая.
WHISPER_MODEL = Path(os.getenv(
    "DICTATION_WHISPER_MODEL",
    str(Path.home() / ".dictation-tool" / "models" / "ggml-large-v3-turbo.bin")))
WHISPER_LANG = os.getenv("DICTATION_WHISPER_LANG", "ru")
# Бюджет промпта в СИМВОЛАХ (не в числе терминов и НЕ в байтах!). Эмпирика 20.07:
# деградирует именно ДЛИНА — 12 кратких форм работают лучше 8 полных титулов.
# ⚠️ ЕДИНИЦЫ: проверенный эталон (топ-13 avadhuty) = 245 символов = 449 байт.
# Кириллица в UTF-8 двухбайтовая, поэтому байты ≠ символы; здесь именно СИМВОЛЫ.
PROMPT_MAX_CHARS = int(os.getenv("DICTATION_PROMPT_MAX_CHARS", "250"))
# Диктовке (B) нужен СВОЙ состав: у личного текста преданного другой контекст —
# Гурудев и община частотнее парампары (канон-состав avadhuty). Если файла нет,
# берём общий словарь.
PROMPT_B = Path.home() / ".dictation-tool" / "prompt-b.txt"

BASE_PROMPT = (
    "Транскрибируй точно. Расставляй знаки препинания, заглавные буквы, "
    "кавычки «» и длинное тире —. Не добавляй ничего лишнего."
)


# ─── Глоссарий → prompt ─────────────────────────────────────────────────────

def _load_glossary() -> str:
    """Начало словаря в пределах бюджета PROMPT_MAX_CHARS → подсказка whisper.

    ⚠️ ДЛИНА ПРОМПТА КРИТИЧНА (эмпирика 20.07): деградирует именно ДЛИНА, а не
    число терминов — при 40 терминах (~1358 симв.) ломаются даже имена на первых
    позициях (гуру-пранама → «Бималавадхуд»), а 12 КРАТКИХ форм (348 симв.)
    работают отлично. Слать весь словарь (99, 2026 симв.) — худшая точка кривой.
    Поэтому режем по БЮДЖЕТУ СИМВОЛОВ, а не по счёту: краткие произносимые формы
    дешевле полных титулов, их влезает больше. Порядок = канон-приоритет avadhuty.
    """
    source = PROMPT_B if PROMPT_B.exists() else GLOSSARY
    if not source.exists():
        return ""
    terms: list[str] = []
    used = 0
    for raw in source.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if used + len(line) + 2 > PROMPT_MAX_CHARS:
            break
        terms.append(line)
        used += len(line) + 2
    if not terms:
        return ""
    # ⚠️ РАЗДЕЛИТЕЛЬ «. », НЕ ЗАПЯТАЯ (полевая находка avadhuta 20.07 на реальных
    # лекциях): whisper копирует СТИЛЬ промпта. Список через запятую заставляет его
    # выдавать сплошной текст без единой точки — и терять слова. Точка+пробел
    # возвращает пунктуацию и заодно улучшает распознавание составных имён.
    # На синтетике это НЕ видно: на коротких фразах пунктуация не проявляется.
    return "Правильные написания имён и терминов. " + ". ".join(terms) + "."


def _build_prompt() -> str:
    glossary = _load_glossary()
    return f"{BASE_PROMPT} {glossary}".strip() if glossary else BASE_PROMPT


# ─── Пост-коррекция (ТОЛЬКО личный текст преданного) ────────────────────────

def _apply_corrections(text: str) -> str:
    """Точные замены целого слова по словарю коррекций; каждая — в лог (прозрачность).

    Условия avadhuta (канон-решение 20.07): только из списка, ничего вне него,
    регистр/падежи не «умничаем». Модуль A (лекции) это НЕ вызывает — слово Гуру
    машина не правит, там вычитка Дживаны.
    """
    if not text or not CORRECTIONS.exists():
        return text
    for raw in CORRECTIONS.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "→" not in line:
            continue
        wrong, right = (p.strip() for p in line.split("→", 1))
        if not wrong or not right:
            continue
        # Замена — ЛИТЕРАЛОМ (lambda возвращает right дословно), НЕ raw-строкой:
        # иначе right с «\» (напр. «\1», «C:\путь») Python примет за бэкреференс/эскейп
        # → re.error → пустой stdout → диктовка молча мертва у всех до ручной правки.
        # try/except — на всякий: битую пару пропускаем с логом (видно в кнопке А), не роняем всё.
        try:
            fixed = re.sub(rf"(?<!\w){re.escape(wrong)}(?!\w)", lambda _m: right, text)
        except re.error as exc:
            log("ERROR пропущена некорректная поправка")
            continue
        if fixed != text:
            log("применена поправка")
            text = fixed
    return text


# ─── Логирование в stderr (stdout = только финальный текст) ─────────────────

ERROR_LOG = Path.home() / ".dictation-tool" / "error.log"


def log(msg: str) -> None:
    print(f"[dictation] {msg}", file=sys.stderr, flush=True)
    # Ошибки дублируем в файл — для кнопки «Сообщить о проблеме» (собирает хвост).
    if "ERROR" in msg:
        try:
            with ERROR_LOG.open("a", encoding="utf-8") as f:
                f.write(f"{msg}\n")
            # не даём логу расти бесконечно — держим последние ~50 строк
            lines = ERROR_LOG.read_text(encoding="utf-8").splitlines()
            if len(lines) > 50:
                ERROR_LOG.write_text("\n".join(lines[-50:]) + "\n", encoding="utf-8")
        except Exception:
            pass


# ─── Основной поток ─────────────────────────────────────────────────────────

def main() -> int:
    # Ждём wav до 3.5с, а не отказываем мгновенно. Hammerspoon запускает нас
    # через 0.5с после стопа, но record.py может дописывать файл дольше:
    # при зависшем закрытии PortAudio его сторож пишет wav только на ~2-й
    # секунде (emergency flush, класс 16.08/29.08). Раньше это мгновенно
    # превращалось в rc=1 «микрофон занят» и потерю продиктованного.
    import time as _time
    _waited = 0.0
    while not AUDIO_FILE.exists() and _waited < 3.5:
        _time.sleep(0.25)
        _waited += 0.25
    if _waited:
        log(f"wav появился через {_waited:.2f}с ожидания" if AUDIO_FILE.exists()
            else f"wav так и не появился за {_waited:.2f}с")
    # ⚠️ Оба ранних выхода ОБЯЗАНЫ звать _cleanup() (находка Kauśala 30.08,
    # разбор v1.0.16): это единственные выходы без него. Без _cleanup wav
    # оставался на диске, и СЛЕДУЮЩАЯ неудачная запись отдавала человеку
    # ПРОШЛЫЙ текст вместо своего. Подмена хуже потери: потерю видно, её — нет.
    if not AUDIO_FILE.exists():
        log("ERROR: no audio file")
        _cleanup()
        return 1

    # 1. Загрузить WAV
    try:
        sample_rate, audio = wavfile.read(str(AUDIO_FILE))
    except Exception as exc:
        log(f"ERROR reading WAV: {exc}")
        _cleanup()
        return 2

    audio = np.asarray(audio).astype(np.int16)
    if audio.ndim > 1:
        audio = audio[:, 0]  # моно из стерео

    # 2. VAD pre-check
    vad_result = check_voice(audio, sample_rate=sample_rate)
    log(f"VAD: {vad_result.reason}")
    if not vad_result.has_voice:
        log("→ Whisper не вызывается (VAD = no voice)")
        _cleanup()
        # rc=5, НЕ 0: «речи не распознано» и «успех» — разные события, а раньше оба
        # давали 0 с пустым stdout, и клавиша молчала одинаково. Молчание не отличает
        # «не расслышал» от «инструмент сломан» — человек решает, что сломан.
        return 5

    # 2b. Обрезка хвостовой тишины ПЕРЕД whisper (класс-фикс, observed 30.08:
    #     «Нет, ну, может, и много далее уже» дописывалось к диктовке Арджуны).
    #     Тишина в конце — приглашение модели дорисовать титр/филлер; убираем
    #     приглашение целиком, вместо погони за каждой фразой блоклистом.
    #     Перезаписываем файл атомарно только если срезали ≥0.5с — whisper-cli
    #     читает файл, а не массив.
    trimmed = trim_trailing_silence(audio, sample_rate=sample_rate)
    cut_sec = (len(audio) - len(trimmed)) / sample_rate
    if cut_sec >= 0.5:
        _trim_tmp = str(AUDIO_FILE) + ".trim"
        wavfile.write(_trim_tmp, sample_rate, trimmed)
        os.replace(_trim_tmp, str(AUDIO_FILE))
        log(f"хвостовая тишина обрезана: {cut_sec:.1f}с (анти-дорисовка)")

    # 3. + 4. Локальный whisper.cpp (whisper-cli) — офлайн, приватно (голос не уходит)
    import hashlib
    try:
        with WHISPER_MODEL.open("rb") as model:
            if hashlib.file_digest(model, "sha256").hexdigest() != "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69":
                raise ValueError()
    except (OSError,ValueError):
        log(f"ERROR: модель не найдена: {WHISPER_MODEL} (установщик качает её при установке)")
        _cleanup()
        return 3
    prompt = _build_prompt()
    try:
        proc = subprocess.run(
            # БЕЗ -nt. Ключ называется «no timestamps» и выглядит как выбор
            # формата, но он МЕНЯЕТ РАСПОЗНАВАНИЕ: движок порождает таймкод-токены
            # в той же последовательности, что и слова. В модуле A (лекции) его
            # убрали в августе: там он терял заметную часть речи.
            #
            # ЧЕСТНЫЙ ЗАМЕР 21.09 на пяти живых записях Арджуны, в БОЕВОЙ
            # конфигурации (то есть со словарным промптом): с -nt 511 слов,
            # без -nt 517 → разница всего +1,2%, и вся она на одной записи (+6).
            # Первый мой замер дал −19,9%, но он был сделан БЕЗ промпта, которого
            # в работе не бывает: сравнивалась конфигурация, которая не
            # существует. Число из него в код не попало — оставляю этот след,
            # чтобы никто не «вернул» тот страшный процент как обоснование.
            #
            # Почему всё же убираю ключ, ради 1,2%: он влияет на распознавание,
            # а не на формат, и его действие на длинных записях непредсказуемо
            # (в модуле A это стоило расследования). Срез таймкодов постфактум
            # даёт тот же текст без этой неопределённости, и два модуля наконец
            # живут по одному правилу.
            [WHISPER_BIN, "-m", str(WHISPER_MODEL), "-f", str(AUDIO_FILE),
             "-l", WHISPER_LANG, "-np", "--prompt", prompt],
            capture_output=True, text=True, timeout=300,
        )
    except FileNotFoundError:
        log(f"ERROR: whisper-cli не найден: {WHISPER_BIN} (установщик кладёт свой бинарь)")
        _cleanup()
        return 3
    except subprocess.TimeoutExpired:
        log("ERROR: whisper-cli timeout (>300с)")
        _cleanup()
        return 4
    if proc.returncode != 0:
        # НЕ пишем хвост stderr: его содержимое мы не контролируем, а при некоторых
        # отказах распознаватель успевает вывести кусок распознанного. Кода возврата
        # для разбора достаточно; это третье место того же класса за сутки — два
        # других (текст исключения в пробе вставки и в логе) закрыты так же.
        log(f"ERROR whisper-cli rc={proc.returncode} (вывод не пишем: там может быть речь)")
        _cleanup()
        return 4
    text = _srezat_taymkody(proc.stdout or "")

    # Диагностика БЕЗ содержимого. До 09.09 здесь печаталось {text!r}: каждая
    # удачная диктовка клала свою речь в лог открытым текстом (83 строки на момент
    # правки). Хвост stderr распознавателя закрыт строкой выше — а эта строка рядом
    # лила то же самое ВСЕГДА, а не при отказе. Нашлась отрицательным контролем:
    # искал не «это место», а весь класс «в лог идёт то, чего мы не контролируем».
    # Метрики сохраняют всю диагностику, ради которой строка заводилась:
    #   • урезание речи ловит «зн/мин речи» — тот же оракул плотности, что поймал
    #     негодный перегон 06.09 (он считает на минуту РЕЧИ, не звука);
    #   • зацикливание ловит доля уникальных слов: у петли она обваливается.
    # Содержимое остаётся доступным: удача — в history.json, отказ — в каталоге
    # несостоявшихся. Оба 600, и оба чистятся; лог не чистится.
    _w = text.split()
    _speech_sec = vad_result.duration_sec * vad_result.voice_ratio
    _dens = len(text) / (_speech_sec / 60) if _speech_sec > 0.5 else 0.0
    log(f"Whisper (local) вернул: {len(text)} знаков, {len(_w)} слов, "
        f"уникальных {len(set(_w)) * 100 // max(len(_w), 1)}%, "
        f"{_dens:.0f} зн/мин речи (содержимое не пишем)")

    # 5a. Отсечение «титрового» хвоста, ПРИКЛЕЕННОГО к концу нормальной речи.
    #     Делается ДО is_hallucination намеренно: тот отвечает на вопрос «весь ли
    #     текст — выдумка» и отбросил бы ВСЮ продиктованную мысль вместе с мусором.
    #     Случай Арджуны 2026-08-14/15: «…Субтитры сделал DimaTorzok» прилипал
    #     хвостом к реальной диктовке. is_hallucination с ^…$ его не ловил (текст
    #     начинается с речи, а не с «Субтитры»), и хвост вставлялся в курсор.
    #     strip_tail_artifacts режет ТОЛЬКО хвост ($-привязка), речь сохраняется.
    # 4b. Зацикливание движка. whisper на однородном материале начинает повторять
    #     одну фразу десятками раз. 06.09 так пропала Джая Дхвани: 90 секунд речи
    #     превратились в 25 повторов одной строки. Это НЕ галлюцинация-вставка
    #     (та ловится ниже) и не хвост — это негодный результат целиком.
    looped, phrase, count = detect_repetition_loop(text)
    if looped:
        # Фразу не печатаем: полный текст сохраняется строкой ниже, в каталог
        # несостоявшихся (700/600). Длины и числа повторов хватает для разбора.
        log(f"→ ЗАЦИКЛИВАНИЕ движка: фраза {len(phrase)} зн. повторена {count} раз подряд")
        log(f"→ запись сохранена: {_save_failed_audio('зацикливание')}")
        log(f"→ текст сохранён: {_save_failed_text('зацикливание', text)}")
        _cleanup()
        return 7

    ts = strip_tail_artifacts(text)
    if ts.stripped:
        # Осознанный вычет: сам отрезанный хвост печатаем (обрезая до 60 зн.) —
        # это выдумка МАШИНЫ по нашему же списку шаблонов, и её видимость нужна,
        # чтобы список пополнять. А «осталось» — это речь, вместо неё длина.
        log(f"→ Отрезан хвост-выдумка: {ts.stripped[:60]!r}; осталось {len(ts.text)} знаков")
        text = ts.text

    # 5b. Post-filter — по ОСТАТКУ. Если после отсечения ничего не осталось,
    #     значит весь ответ и был выдумкой: паттерн ^$ его поймает → rc=6.
    hf = is_hallucination(text)
    if hf.is_hallucination:
        log(f"→ Отфильтровано как галлюцинация (matched: {hf.matched_pattern!r})")
        # фильтр может ошибиться — человек вправе увидеть, что у него отняли
        log(f"→ запись сохранена: {_save_failed_audio('фильтр')}")
        log(f"→ текст сохранён: {_save_failed_text('фильтр', text)}")
        _cleanup()
        # rc=6: распознанное СНЯТО фильтром как машинная вставка. Отдельный код, потому
        # что человеку надо сказать разное: «не расслышал» ≠ «расслышал, но это была
        # вставка whisper». Во втором случае повтор фразы, скорее всего, не поможет.
        return 6

    # 6. Пост-коррекция (личный текст преданного) → чистый stdout
    text = _apply_corrections(text)
    _keep_recording(text)   # до уборки: _cleanup() удаляет wav
    print(text)
    _cleanup()
    return 0




def _save_failed_text(reason: str, text: str) -> str:
    """Сохранить ТЕКСТ, задержанный фильтром, рядом с записью.

    Человек вправе увидеть, что именно у него отняли: фильтр может ошибиться, и
    тогда «служебная фраза» окажется его словами. Срок хранения ограничен —
    старше SAVE_KEEP_DAYS удаляется при следующем запуске."""
    from datetime import datetime, timedelta
    try:
        dst_dir = Path.home() / ".dictation-tool" / "несостоявшиеся-записи"
        dst_dir.mkdir(parents=True, exist_ok=True)
        stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
        dst = dst_dir / f"{stamp}-{reason}.txt"
        dst.write_text(text or "", encoding="utf-8")
        os.chmod(dst, 0o600)
        # уборка по сроку: надиктованное не должно копиться бессрочно
        edge = datetime.now() - timedelta(days=SAVE_KEEP_DAYS)
        for old in dst_dir.iterdir():
            try:
                if datetime.fromtimestamp(old.stat().st_mtime) < edge:
                    old.unlink()
            except Exception:
                pass
        return str(dst)
    except Exception as exc:
        return f"(не удалось сохранить текст: {exc})"

def _save_failed_audio(reason: str) -> str:
    """Сохранить запись, которую не удалось превратить в текст.

    06.09.2026: у Арджуны пропала Джая Дхвани — движок зациклился, текст был
    негодный, а wav к тому времени уже удалялся штатной уборкой. Восстановить
    было НЕЧЕГО. Теперь при таком отказе запись остаётся: 90 секунд голоса
    дороже гигиены /tmp, и человек может повторить попытку или отдать файл на
    разбор, а не диктовать всё заново."""
    import shutil
    from datetime import datetime
    try:
        dst_dir = Path.home() / ".dictation-tool" / "несостоявшиеся-записи"
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / f"{datetime.now():%Y%m%d-%H%M%S}-{reason}.wav"
        shutil.copy2(AUDIO_FILE, dst)
        os.chmod(dst, 0o600)          # в записи звучит надиктованное
        return str(dst)
    except Exception as exc:          # сохранение — не повод уронить весь путь
        return f"(не удалось сохранить: {exc})"

def _srezat_taymkody(raw: str) -> str:
    """Убрать метки времени из вывода движка, не трогая сами слова.

    Появилась 21.09.2026 вместе с отказом от -nt. Движок печатает строки вида
    «[00:00:03.120 --> 00:00:07.040]   текст». Срезаем ТОЛЬКО ведущую метку и
    склеиваем строки пробелом: внутри реплики слова не трогаются.
    """
    строки = []
    for l in raw.splitlines():
        l = re.sub(r"^\s*\[[0-9:.,\s>-]+\]\s*", "", l).strip()
        if l:
            строки.append(l)
    return " ".join(строки).strip()

def _keep_recording(text: str) -> None:
    """Сохранить УДАЧНУЮ диктовку — запись и распознанный текст — на несколько дней.

    21.09.2026: в надиктованный текст Арджуны попала чужая фраза, произнесённая
    низким мужским голосом из динамиков ноутбука. По логам источник не нашёлся:
    диктовщик речь не синтезирует, а журнал аудио за те минуты показал только его
    же щелчки. Разобрать такое можно ТОЛЬКО по записи: метрики говорят «норма»
    (818 зн/мин, уникальность 100%), потому что для машины это обычная речь — и
    так и должно быть, чинить оракулы тут нечего.

    Решение владельца: хранить три дня, чтобы разбирать повторяющиеся случаи.
    Срок короткий намеренно — это речь живого человека, а не отладочный мусор.
    """
    if not KEEP_RECORDINGS_FLAG.exists():
        return
    import shutil
    from datetime import datetime, timedelta
    try:
        dst_dir = Path.home() / ".dictation-tool" / "последние-записи"
        dst_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(dst_dir, 0o700)
        stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
        wav = dst_dir / f"{stamp}.wav"
        shutil.copy2(AUDIO_FILE, wav)
        os.chmod(wav, 0o600)
        txt = dst_dir / f"{stamp}.txt"
        txt.write_text(text, encoding="utf-8")
        os.chmod(txt, 0o600)
        edge = datetime.now() - timedelta(days=KEEP_RECORDINGS_DAYS)
        removed = 0
        for old in dst_dir.iterdir():
            try:
                if datetime.fromtimestamp(old.stat().st_mtime) < edge:
                    old.unlink(); removed += 1
            except Exception:
                pass
        log(f"хранение включено: запись и текст оставлены на {KEEP_RECORDINGS_DAYS} дн."
            f"{f', удалено просроченных: {removed}' if removed else ''}")
    except Exception:
        # Причину не печатаем: в тексте ошибки бывает путь и содержимое.
        log("ERROR хранение записи не удалось (путь диктовки при этом не прерываем)")

def _cleanup() -> None:
    # Убираем и .part-огрызок (находка Kauśala 30.08): он остаётся, если
    # record.py прибили SIGKILL'ом посреди атомарной записи. Безвреден
    # (перезаписался бы), но чистый /tmp дешевле объяснений при разборах.
    # ⚠️ СУФФИКСЫ ПЕРЕЧИСЛЕНЫ ЗДЕСЬ ЦЕЛИКОМ. Каждый новый временный файл обязан
    #    попасть в этот список: «.trim» завёлся вместе с тримом хвостовой тишины
    #    и уборкой покрыт не был — ровно тот же недосмотр, что был с «.part».
    for _p in (AUDIO_FILE,
               Path(str(AUDIO_FILE) + ".part"),
               Path(str(AUDIO_FILE) + ".trim")):
        try:
            if _p.exists():
                _p.unlink()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
