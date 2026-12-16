"""
Anti-hallucination post-filter.

После того как Whisper всё-таки вернул какой-то текст (например, VAD
ошибся и пропустил тихое аудио, а Whisper сгенерил что-то из своих
обучающих данных), мы фильтруем по списку известных галлюцинаций.

Список — `vocabulary/known-hallucinations.txt`, одно регулярное выражение
на строку. re.IGNORECASE применяется ко всем.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HALLUCINATION_FILE = REPO_ROOT / "vocabulary" / "known-hallucinations.txt"
DEFAULT_TAIL_ARTIFACTS_FILE = REPO_ROOT / "vocabulary" / "tail-artifacts.txt"


@dataclass
class TailStripResult:
    """Что осталось после отсечения хвоста и какие паттерны сработали."""
    text: str
    stripped: list


@dataclass
class FilterResult:
    is_hallucination: bool
    matched_pattern: Optional[str] = None
    text: str = ""


def _load_patterns(path: Path) -> list[re.Pattern]:
    if not path.exists():
        return []
    patterns: list[re.Pattern] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            patterns.append(re.compile(line, re.IGNORECASE))
        except re.error as exc:
            # Битый regex — пропускаем с тихим warning в stderr
            import sys
            print(f"[anti-hallucination] bad regex {line!r}: {exc}", file=sys.stderr)
    return patterns


def is_hallucination(
    text: str,
    patterns_file: Path = DEFAULT_HALLUCINATION_FILE,
) -> FilterResult:
    """
    Проверяет, является ли текст известной галлюцинацией.

    Возвращает FilterResult.is_hallucination=True если матчится хотя бы
    один паттерн из vocabulary/known-hallucinations.txt.
    """
    text = text.strip() if text else ""

    patterns = _load_patterns(patterns_file)
    for pattern in patterns:
        if pattern.search(text):
            return FilterResult(
                is_hallucination=True,
                matched_pattern=pattern.pattern,
                text=text,
            )

    return FilterResult(is_hallucination=False, text=text)


def strip_tail_artifacts(
    text: str,
    patterns_file: Path = DEFAULT_TAIL_ARTIFACTS_FILE,
) -> TailStripResult:
    """
    Отрезает «титровые» хвосты, ПРИКЛЕЕННЫЕ К КОНЦУ нормальной речи.

    Зачем отдельно от is_hallucination (случай 2026-08-14): диктовщик дописал
    в конец расшифровки «Субтитры создавал DimaTorzok». is_hallucination
    отвечает на вопрос «весь ли текст — выдумка» и отбросил бы ВСЮ
    продиктованную мысль. Здесь вопрос другой: «нет ли выдумки, прилипшей
    к концу» — и ответ сохраняет речь человека.

    Паттерны обязаны быть привязаны к концу ($), иначе вырежут середину.
    Отсечение повторяется: хвосты умеют наслаиваться.
    """
    if not text:
        return TailStripResult(text="", stripped=[])

    # ⛔ Хвостовой паттерн ОБЯЗАН быть привязан к концу ($). Непривязанный вырезал бы
    #    СЕРЕДИНУ продиктованного — молча и необратимо для человека. Файл рассчитан на
    #    пополнение, поэтому проверка стоит в коде, а не в комментарии к файлу: правило,
    #    которое некому проверить, держится ровно до первой правки в спешке.
    patterns = [p for p in _load_patterns(patterns_file) if p.pattern.rstrip().endswith('$')]
    stripped: list = []
    current = text.rstrip()

    # Ограничение витков — защита от паттерна, который матчит пустоту
    for _ in range(10):
        cut = False
        for pattern in patterns:
            match = pattern.search(current)
            if not match:
                continue
            # берём только то, что реально заканчивается в конце строки
            if match.end() < len(current):
                continue
            # ⛔ Обрезаем ТОЛЬКО пробелы и повисший разделитель. Прежняя версия срезала
            #    и «.», «!», «…» — то есть собственное окончание фразы человека. Арджуна
            #    назвал это отдельно: «пропало многоточие». Хвост уносил с собой конец
            #    предложения, и потеря выглядела как небрежность автора, а не как правка.
            head = current[: match.start()].rstrip()
            head = head.rstrip("—–-").rstrip() if head.endswith(("—", "–", "-")) else head
            if head == current:
                continue  # ничего не отрезали — не зацикливаемся
            stripped.append(pattern.pattern)
            current = head
            cut = True
            break
        if not cut:
            break

    return TailStripResult(text=current, stripped=stripped)


def detect_repetition_loop(text: str, min_run: int = 5) -> tuple[bool, str, int]:
    """Подозрение на петлю: одинаковые предложения или короткие сочетания.

    13.09.2026: нормальное начало + «в чат» девять раз внутри предложения
    проходили прежнюю проверку предложений. Добавляем серии из 1–4 слов:
    не менее min_run повторов и не менее 12 слов в серии. Короткое запинание
    под новый порог не попадает. Порог — эвристика, не доказательство ошибки:
    вызывающий код сохраняет звук и черновик для проверки человеком.

    Явные цитаты не проверяем и не склеиваем текст по обе стороны цитаты.
    Нормализация регистра и пунктуации используется только для обнаружения,
    исходный текст эта функция никогда не исправляет и не обрезает.
    """
    min_run = max(2, min_run)
    parts = re.split(r'«[^»]*»|“[^”]*”|"[^"\n]*"', text or "")

    best, phrase = 1, ""
    for part in parts:
        # Короткая фраза между одинаковыми предложениями разрывает серию.
        # Прежний фильтр len > 8 удалял её и склеивал раздельные повторы.
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", part)
                     if s.strip()]
        run = 1
        for a, b in zip(sentences, sentences[1:]):
            if len(a) > 8 and a == b:
                run += 1
                if run > best:
                    best, phrase = run, a
            else:
                run = 1
    if best >= min_run:
        return True, phrase, best

    for part in parts:
        words = re.findall(r"\w+(?:[-’']\w+)*", part.casefold())
        for width in range(1, 5):
            i = 0
            while i + width * min_run <= len(words):
                unit = words[i:i + width]
                count = 1
                end = i + width
                while words[end:end + width] == unit:
                    count += 1
                    end += width
                if count >= min_run and count * width >= 12:
                    return True, " ".join(unit), count
                # Уже проверенную серию не пересчитываем с каждого её слова.
                i += max(1, (count - 1) * width)
    return False, phrase, best
