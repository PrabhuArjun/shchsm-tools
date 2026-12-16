#!/bin/bash
set -e
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$(dirname "$0")" || exit 1
BUNDLE="$(pwd)"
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

fail(){ echo "Установка остановлена. $1" >&2; exit 1; }
verify_bundle . || fail "Подпись или состав пакета не совпали."
DT="$HOME/.dictation-tool"
CONFIG="$HOME/.hammerspoon"
INIT="$CONFIG/init.lua"
FB="$HOME/Desktop/Диктовщик ШЧСМ"
TS="$HOME/.transcriber-shchsm"
TB="$HOME/Desktop/Транскрибатор ШЧСМ"
if [ -e "$HOME/.shchsm-updater/bootstrap.json" ] || grep -qF '.shchsm-updater/runtime/' "$INIT" 2>/dev/null; then
  fail "Этой установкой управляет менеджер обновлений."
fi
for p in "$DT" "$CONFIG" "$INIT" "$DT/b" "$DT/private" "$DT/models" "$DT/vocabulary" "$FB"; do
  [ ! -L "$p" ] || fail "Не могу заменять папки или настройки, доступные по ссылке."
done
if [ -f "$INIT" ]; then
  /usr/bin/awk '/Диктовщик ШЧСМ.*НАЧАЛО/{if (++n>1 || flag) exit 2; flag=1}
   /Диктовщик ШЧСМ.*КОНЕЦ/{if (!flag) exit 2; flag=0} END{if (flag) exit 2}' "$INIT" || fail "Неоднозначные настройки Hammerspoon. Сохранил их без изменений."
fi
if [ "$SHCHSM_AUTOMATED" = 1 ]; then
  IFS= read -r answer && [ "$answer" = "INSTALL D1.0.23" ] || exit 2
else
  /usr/bin/osascript - <<'APPLESCRIPT' >/dev/null || exit 2
display dialog "Что нового в D1.0.23

• Проверка обновлений больше не скачивает архив программы.
• Диктовка не копируется в буфер. Новая история хранится только в памяти.
• При смене приложения текст можно вставить вручную через Shift и клавишу диктовки.
• Сохраним ваши словари, горячую клавишу и установленный Транскрибатор.

При первой установке понадобится интернет и около 2 ГБ. Диктовщик использует микрофон, Hammerspoon и горячие клавиши. Файлы проверены подписью проекта. Системной подписи Apple нет." buttons {"Позже","Установить"} default button 1 cancel button 1 with title "Диктовщик ШЧСМ"
APPLESCRIPT
fi
command -v brew >/dev/null || fail "Сначала нужен Homebrew с brew.sh."
for tool in whisper-cpp ffmpeg python@3.14; do
  brew list "$tool" >/dev/null 2>&1 || brew install "$tool"
done
[ -d /Applications/Hammerspoon.app ] || brew install --cask hammerspoon
[ -d /Applications/Hammerspoon.app ] || fail "Не установлен Hammerspoon."
command -v whisper-cli >/dev/null && command -v ffmpeg >/dev/null || fail "Не найден движок."
PYBIN="$(command -v python3.14)" || fail "Нужен Python 3.14."
case "$PYBIN" in /opt/homebrew/bin/python3.14|/usr/local/bin/python3.14) ;; *) fail "Ожидается Python 3.14 из Homebrew.";; esac
mkdir -p "$DT/private" "$DT/models" "$DT/vocabulary" "$CONFIG" "$FB"
chmod 700 "$DT" "$DT/private"
MODEL="$DT/models/ggml-large-v3-turbo.bin"
verify_model(){
  [ -f "$1" ] && [ "$(stat -Lf%z "$1")" = 1624555275 ] && [ "$(/usr/bin/shasum -a 256 < "$1" | cut -d' ' -f1)" = 1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69 ]
}
if ! verify_model "$MODEL"; then
  [ ! -L "$MODEL" ] && [ ! -d "$MODEL" ] || fail "Общая модель не прошла проверку."
  part=$(mktemp "$DT/models/.part.XXXXXXXX")
  trap 'rm -f "$part"' EXIT
  curl -q --proto '=https' --proto-redir '=https' -fL --max-filesize 1624555275 -o "$part" https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin
  verify_model "$part" || fail "Модель не прошла проверку SHA-256."
  mv "$part" "$MODEL"
  trap - EXIT
fi
stage=$(mktemp -d "$DT/.install.XXXXXXXX")
trap 'if [ -d "$stage" ]; then /bin/rm -rf "$stage"; fi' EXIT
mkdir "$stage/b"
for file in check-glossary.py anti_hallucination.py check_update.py record.py transcribe.py vad.py check-update.sh requirements.txt; do
  cp "$BUNDLE/b/$file" "$stage/b/"
done
chmod +x "$stage/b/check-update.sh"
"$PYBIN" -I -m venv "$stage/b/venv"
VP="$stage/b/venv/bin/python"
PIP_CONFIG_FILE=/dev/null "$VP" -I -m pip --isolated --disable-pip-version-check install --quiet --index-url https://pypi.org/simple --require-hashes --only-binary=:all: -r "$stage/b/requirements.txt"
"$VP" -I -c "import sounddevice, scipy, numpy, webrtcvad" || fail "Проверка библиотек не прошла."
key=F5; code=96
if [ -s "$INIT" ] && ! grep -q 'dictationShchsmF5Tap' "$INIT"; then key=F6; code=97; fi
if [ -f "$INIT" ]; then
  cp "$INIT" "$stage/original.lua"
  sed '/Диктовщик ШЧСМ.*НАЧАЛО/,/Диктовщик ШЧСМ.*КОНЕЦ/d' "$INIT" > "$stage/init.lua"
else : > "$stage/init.lua"; fi
echo "" >> "$stage/init.lua"
sed -e "s|__KEYNAME__|$key|g" -e "s|__KEYCODE__|$code|g" -e "s|__TAPVAR__|dictationShchsm${key}Tap|g" \
    -e "s|__PYBIN__|$PYBIN|g" -e "s|__PYVER__|python3.14|g" "$BUNDLE/b/dictation-block.lua.template" >> "$stage/init.lua"
if [ -f "$stage/original.lua" ]; then cmp -s "$INIT" "$stage/original.lua" || fail "Настройки изменились во время установки."; else [ ! -e "$INIT" ] || fail "Настройки изменились."; fi
for file in glossary.txt corrections.txt prompt-b.txt vocabulary/known-hallucinations.txt vocabulary/tail-artifacts.txt; do
  if [ ! -e "$DT/$file" ] && [ ! -L "$DT/$file" ]; then cp -n "$BUNDLE/$file" "$DT/$file"; fi
done
for file in "Сообщить о проблеме.command" "Проверить обновления.command" "Обновить словарь.command"; do
  [ ! -L "$FB/$file" ] && [ ! -d "$FB/$file" ] || fail "Не удалось проверить путь к кнопке."
  cp "$BUNDLE/feedback/$file" "$FB/$file"; chmod +x "$FB/$file"
done
# Preserve the earlier dictation bundle feature on first setup, never change an existing transcriber.
if [ ! -e "$TB" ] && [ ! -L "$TB" ] && [ ! -e "$TS" ] && [ ! -L "$TS" ]; then
  mkdir -p "$TS/models" "$TB/Положите аудио сюда" "$TB/Готовые тексты"
  cp -cL "$MODEL" "$TS/models/ggml-large-v3-turbo.bin" || cp -L "$MODEL" "$TS/models/ggml-large-v3-turbo.bin"
  cp "$BUNDLE/glossary.txt" "$TS/glossary.txt"
  cp "$BUNDLE/a/Player.html" "$TS/Player.html"
  cp "$BUNDLE/a/mac/Транскрибировать.command" "$TB/ТРАНСКРИБИРОВАТЬ.command"
  chmod +x "$TB/ТРАНСКРИБИРОВАТЬ.command"
fi
backup=$(mktemp -d "$DT/backup.XXXXXXXX")
if [ -f "$INIT" ]; then cp "$INIT" "$backup/init.lua"; fi
[ ! -L "$DT/VERSION" ] && [ ! -d "$DT/VERSION" ] || fail "Не удалось проверить папку версии."
if [ -d "$DT/b" ]; then mv "$DT/b" "$backup/b"; fi
if ! mv "$stage/b" "$DT/b"; then
  if [ -d "$backup/b" ]; then mv "$backup/b" "$DT/b"; fi
  fail "Не удалось установить инструменты."
fi
if ! mv "$stage/init.lua" "$INIT"; then
  mv "$DT/b" "$stage/b"
  if [ -d "$backup/b" ]; then mv "$backup/b" "$DT/b"; fi
  fail "Не удалось обновить настройки."
fi
cp "$BUNDLE/VERSION" "$DT/VERSION"
echo "Установлено D1.0.23. В Hammerspoon выберите Reload Config. Клавиша диктовки — $key."
echo "Микрофон и управление клавиатурой разрешайте только доверенному Hammerspoon."
echo "Закройте это окно после проверки. Проверка обновлений доступна в папке Диктовщик ШЧСМ."
if [ "$SHCHSM_AUTOMATED" != 1 ]; then read -r -p "Enter — закрыть…" _; fi
