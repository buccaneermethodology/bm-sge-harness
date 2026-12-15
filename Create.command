#!/bin/sh
# Finder may start this script in the user's home directory.
cd -P -- "$(dirname "$0")" || exit 1
status=1
for python in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
    if "$python" -I -B -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        "$python" -I -B create.py
        status=$?
        printf '\n按回车关闭 / Press Return to close...'
        read -r answer
        exit "$status"
    fi
done
printf '请安装 Python 3.10 或以上版本 / Install Python 3.10+.\n按回车关闭 / Press Return to close...'
read -r answer
exit 1
