#!/bin/sh
# Finder 启动时工作目录可能是用户主目录，始终以启动器所在的 APP 为准。
cd -P -- "$(dirname "$0")" || exit 1
status=1
for python in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
    if "$python" -I -B -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        "$python" -I -B .sge/update.py "$@"
        status=$?
        break
    fi
done
if [ "${status}" -ne 0 ]; then
    printf '\n升级未完成。请检查上方提示，确认已安装 Python 3.10+ 和 Git。\n'
fi
if [ -t 0 ]; then
    printf '\n按回车关闭 / Press Return to close...'
    read -r answer
fi
exit "$status"
