#!/bin/bash
# Транскрибатор ШЧСМ — установка для macOS (двойной клик, один раз)
cd "$(dirname "$0")" || exit 1
clear
umask 077
verify_bundle() {
  (
    cd "$1" || exit 1
    /usr/bin/openssl dgst -sha256 -verify <(cat <<'PUBLICKEY'
-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAp6aR822I5qbSTXTKQTOW
WlAfl+tJJJUHrSpkAGwFZZ8Ys5NYh4vcST5tSw4FhzvFLZ/Bij1x0/N+jjUTXXZs
am7L61c/zm2ucThviqwvA4v7zCJrr3OhsbO3fB0u0TT44j7RTDBVstsaBrC4CppL
VYspzkECw/XSf0xlQwSUqIItbwtvZwwIjWsoUZVGnHS6d6/gTWJyCgNd1j0Qtdvc
KFXTbKoBIWGPphD/WriceiHfVAXKUodU6Qp6nZt65Y3ytZxcF0piy+MaXKuht/XY
R60ETxEtqPX4LWjU6aN5YYLYkovUa/0JbDrHspgdGOylYJYhdFXvhlYNaALGvwc6
UrxkoAwHlSOwnEJKsJDHY8DhyNG9wzUBcxyEXqyVc1tq4Nxb/+qoSIonditpOKgV
tTXNiC8cHZAKzZjfThysoKb7ZHe7pOmgk8KR/LMeXlo2ty0KHNYcX9wQLPiedo8D
pinfs9QO5xqoxdvVO6gIFGpI97u7LOtw0Sxq0aybKOGhAgMBAAE=
-----END PUBLIC KEY-----
PUBLICKEY
    ) -signature FILES.sig FILES.sha256 >/dev/null || exit 1
    /usr/bin/shasum -a 256 -c FILES.sha256 >/dev/null || exit 1
    while IFS= read -r record; do
      name="${record:66}"
      [ -f "$name" ] && [ ! -L "$name" ] || exit 1
    done < FILES.sha256
  )
}
if ! verify_bundle ..; then echo "Подпись или файлы не совпали. Установка остановлена."; exit 1; fi
echo "══════════════════════════════════════════════"
echo "   🎙  Транскрибатор ШЧСМ — установка (macOS)"
echo "══════════════════════════════════════════════"
echo ""

# PATH при двойном клике из Finder урезан — добавляем оба пути Homebrew явно
# (/opt/homebrew — Apple Silicon, /usr/local — Intel), иначе brew «не найден» на ровном месте.
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

HOME_DIR="$HOME/.transcriber-shchsm"
if [ -e "$HOME/.shchsm-updater/bootstrap.json" ] || grep -qF '.shchsm-updater/runtime/' "$HOME/Desktop/Транскрибатор ШЧСМ/ТРАНСКРИБИРОВАТЬ.command" 2>/dev/null; then
  echo "Установкой управляет менеджер. Для просмотра используйте Player.html из архива."
  exit 1
fi
MODEL_DIR="$HOME_DIR/models"
MODEL="$MODEL_DIR/ggml-large-v3-turbo.bin"
MODEL_URL="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin"
MODEL_SHA=1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69
verify_model() {
  [ -f "$1" ] && [ "$(stat -Lf%z "$1")" = 1624555275 ] &&
    [ "$(/usr/bin/shasum -a 256 < "$1" | cut -d' ' -f1)" = "$MODEL_SHA" ]
}

# Only the local installer can start an installation. Close, Escape, Enter and errors cancel.
confirm_install() {
  if [ "${SHCHSM_AUTOMATED:-}" = 1 ]; then
    IFS= read -r answer && [ "$answer" = "INSTALL T1.3.1" ]
    return
  fi
  /usr/bin/osascript - <<'APPLESCRIPT' >/dev/null
display dialog "Что нового в T1.3.1

• Теперь перед обновлением можно посмотреть список изменений.
• Транскрибатор проверяет, что модель распознавания не была изменена.
• При обработке записи конвертер не открывает ссылки в интернете.

Обновятся плеер и кнопка запуска. При первой установке понадобится около 2 ГБ для программ и модели. Записи, тексты и ваш словарь сохранятся.

Файлы проверены по подписи проекта. Система не подтверждала издателя. Если сомневаетесь в источнике, выберите «Позже»." with title "Транскрибатор ШЧСМ" buttons {"Позже", "Установить"} default button 1 cancel button 1
APPLESCRIPT
}
if ! confirm_install; then echo "Установка отменена. Файлы не изменены."; exit 2; fi
mkdir -p "$MODEL_DIR" || exit 1

# 1. Homebrew (менеджер программ для Mac)
if ! command -v brew >/dev/null 2>&1; then
  echo "⚠️  Нужен Homebrew (бесплатный менеджер программ)."
  echo "   Открываю сайт установки — поставьте по инструкции и запустите этот файл снова."
  open "https://brew.sh" 2>/dev/null
  read -p "Enter — закрыть..." _; exit 0
fi
echo "✅ Homebrew есть"

# 2. Движок распознавания речи + конвертер аудио
echo "→ Ставлю движок (whisper) и конвертер (ffmpeg)…"
brew list whisper-cpp >/dev/null 2>&1 || brew install whisper-cpp
brew list ffmpeg      >/dev/null 2>&1 || brew install ffmpeg
# Проверяем РЕЗУЛЬТАТ, а не факт запуска: молчаливый провал brew иначе даёт ложное «готово»
if ! command -v whisper-cli >/dev/null 2>&1; then
  echo "❌ Движок распознавания не установился."
  echo "   Попробуйте выполнить вручную:  brew install whisper-cpp"
  read -p "Enter…" _; exit 1
fi
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "❌ Конвертер аудио не установился."
  echo "   Попробуйте выполнить вручную:  brew install ffmpeg"
  read -p "Enter…" _; exit 1
fi
echo "✅ Движок и конвертер готовы"

# 3. Языковая модель (~1,5 ГБ, скачивается один раз)
if verify_model "$MODEL"; then
  echo "✅ Модель проверена"
else
  if [ -L "$MODEL" ] || [ -d "$MODEL" ]; then
    echo "Общая модель не прошла проверку. Файл по ссылке оставлен без изменений."
    exit 1
  fi
  echo "→ Скачиваю модель (~1,5 ГБ, один раз, может занять несколько минут)…"
  # Качаем во временный файл и переносим только целую — иначе обрыв связи оставит
  # битый файл, который при следующем запуске примут за готовый.
  TMP_MODEL=$(mktemp "$MODEL_DIR/.model.XXXXXXXX") || exit 1
  trap 'rm -f "$TMP_MODEL"' EXIT
  curl -q --proto '=https' --proto-redir '=https' -L --fail --max-filesize 1624555275 -o "$TMP_MODEL" "$MODEL_URL" || {
    echo "❌ Не скачалась модель — проверьте интернет и запустите снова"; read -p "Enter…" _; exit 1; }
  if ! verify_model "$TMP_MODEL"; then
    echo "❌ Модель не прошла проверку SHA-256. Загрузка отклонена."
    exit 1
  fi
  mv -f "$TMP_MODEL" "$MODEL" || exit 1
  trap - EXIT
  echo "✅ Модель скачана"
fi

# 4. Глоссарий имён и терминов ШЧСМ (без него имена ачарьев распознаются неверно —
#    молчать о провале нельзя, иначе преданный получит текст с искажёнными именами)
if [ ! -e "$HOME_DIR/glossary.txt" ] && ! cp -n "../glossary.txt" "$HOME_DIR/glossary.txt" 2>/dev/null; then
  echo "❌ Не удалось установить словарь имён (нет файла glossary.txt рядом с установщиком)."
  echo "   Распакуйте архив целиком и запустите установщик из папки «mac»."
  read -p "Enter…" _; exit 1
fi
echo "✅ Словарь имён и терминов установлен"

# 5. Простые папки на Рабочем столе + кнопка запуска рядом (всё в одном месте)
BASE_DIR="$HOME/Desktop/Транскрибатор ШЧСМ"
mkdir -p "$BASE_DIR/Положите аудио сюда" "$BASE_DIR/Готовые тексты"
if ! cp "../Player.html" "$HOME_DIR/Player.html" || ! cp "Транскрибировать.command" "$BASE_DIR/ТРАНСКРИБИРОВАТЬ.command" 2>/dev/null; then
  echo "❌ Не удалось создать кнопку «ТРАНСКРИБИРОВАТЬ» на Рабочем столе."
  read -p "Enter…" _; exit 1
fi
chmod +x "$BASE_DIR/ТРАНСКРИБИРОВАТЬ.command" || {
  echo "❌ Кнопка создана, но не запускается (не удалось выдать права)."; read -p "Enter…" _; exit 1; }
echo "✅ Папка «Транскрибатор ШЧСМ» создана на Рабочем столе"
echo ""
echo "══════════════════════════════════════════════"
echo " ✅ ГОТОВО. Как пользоваться (три шага):"
echo ""
echo "   На Рабочем столе появилась папка «Транскрибатор ШЧСМ»."
echo "   Внутри неё:"
echo "     1. «Положите аудио сюда»  — киньте туда лекцию/голосовое/запись"
echo "     2. «ТРАНСКРИБИРОВАТЬ»     — дважды щёлкните по нему"
echo "     3. «Готовые тексты»       — откройте HTML и выберите запись"
echo ""
echo "   Имя текста = имя вашего аудио + пометка «(транскрипция)»."
echo "   Например:  Лекция 5 июля.mp3  →  Лекция 5 июля (транскрипция).txt"
echo "══════════════════════════════════════════════"
[ "${SHCHSM_AUTOMATED:-}" = 1 ] && exit 0
open "$BASE_DIR" 2>/dev/null
read -p "Enter — закрыть…" _
