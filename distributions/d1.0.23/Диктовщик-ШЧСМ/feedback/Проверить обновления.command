#!/bin/bash
ver=$(/bin/bash "$HOME/.dictation-tool/b/check-update.sh" --manual)
case $? in
  0) echo "У вас последняя версия Диктовщика." ;;
  10) /usr/bin/osascript - "$ver" <<'OSA' && /usr/bin/open 'https://github.com/PrabhuArjun/shchsm-tools/releases/latest'
on run argv
  display dialog ("Доступен Диктовщик " & item 1 of argv & ". Подпись проекта проверена. Посмотрите список изменений на странице выпуска. Загрузка и установка требуют отдельного решения.") buttons {"Позже","Что нового"} default button 1 cancel button 1 with title "Диктовщик ШЧСМ"
end run
OSA
  ;;
  *) echo "Не удалось подтвердить выпуск. Проверьте подключение или повторите позже. Ничего не установлено." ;;
esac
read -r -p "Enter — закрыть…" _
