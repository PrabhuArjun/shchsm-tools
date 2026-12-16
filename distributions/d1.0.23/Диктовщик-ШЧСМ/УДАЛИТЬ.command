#!/bin/bash
set -e
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
config="$HOME/.hammerspoon/init.lua"
echo "Отключить клавишу Диктовщика? Записи, словари, программы и настройки других клавиш сохранятся."
echo "Для подтверждения введите ОТКЛЮЧИТЬ"
read -r reply
[ "$reply" = ОТКЛЮЧИТЬ ] || exit 2
[ -f "$config" ] && [ ! -L "$config" ] && [ ! -L "$HOME/.hammerspoon" ] || exit 1
awk '/Диктовщик ШЧСМ.*НАЧАЛО/{if (++n>1 || active) exit 2;active=1}
     /Диктовщик ШЧСМ.*КОНЕЦ/{if (!active) exit 2;active=0} END{if (active || n!=1) exit 2}' "$config" || exit 1
backup=$(mktemp "$HOME/.hammerspoon/backup.XXXXXXXX")
cp "$config" "$backup"
stage=$(mktemp "$HOME/.hammerspoon/remove.XXXXXXXX")
sed '/Диктовщик ШЧСМ.*НАЧАЛО/,/Диктовщик ШЧСМ.*КОНЕЦ/d' "$backup" >"$stage"
cmp -s "$config" "$backup" || exit 1
mv "$stage" "$config"
echo "Клавиша удалена из настроек. В Hammerspoon нажмите Reload Config. Личные папки оставлены на месте."
