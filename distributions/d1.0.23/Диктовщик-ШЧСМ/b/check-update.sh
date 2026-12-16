#!/bin/bash
umask 077
export PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin
exec "$HOME/.dictation-tool/b/venv/bin/python" -I "$HOME/.dictation-tool/b/check_update.py" "$@"
