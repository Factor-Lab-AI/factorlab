#!/bin/sh
set -u

usage_error() {
    printf '错误：%s\n' "$1" >&2
    printf '用法：%s [--port N]\n' "${0##*/}" >&2
    exit 2
}

script=$0
while [ -L "$script" ]; do
    link=$(readlink "$script") || break
    case $link in
        /*) script=$link ;;
        *)
            case $script in
                */*) script=${script%/*}/$link ;;
                *) script=$link ;;
            esac
            ;;
    esac
done
case $script in
    */*) script_dir=${script%/*} ;;
    *) script_dir=. ;;
esac
[ -n "$script_dir" ] || script_dir=/
if ! project_root=$(CDPATH= cd -P -- "$script_dir" 2>/dev/null && pwd -P); then
    printf '错误：无法定位启动脚本所在目录：%s\n' "$script_dir" >&2
    exit 1
fi

port=
port_seen=0
while [ $# -gt 0 ]; do
    case $1 in
        --port)
            [ $# -ge 2 ] || usage_error "端口参数 --port 缺少值（需要 1 到 65535 的十进制整数）"
            port=$2
            shift 2
            ;;
        --port=*)
            port=${1#--port=}
            shift
            ;;
        *)
            usage_error "不支持的参数：$1（只允许 --port N 或 --port=N，不能传入 --project 等其它参数）"
            ;;
    esac
    [ "$port_seen" -eq 0 ] || usage_error "端口参数 --port 只能指定一次"
    port_seen=1
    case $port in
        ''|*[!0-9]*) usage_error "端口必须是 1 到 65535 的十进制整数：$port" ;;
    esac
    digits=$port
    while :; do
        case $digits in
            0*) digits=${digits#0} ;;
            *) break ;;
        esac
    done
    if [ -z "$digits" ] || [ "${#digits}" -gt 5 ] || { [ "${#digits}" -eq 5 ] && [ "$digits" -gt 65535 ]; }; then
        usage_error "端口超出范围（1 到 65535）：$port"
    fi
    port=$digits
done

if [ ! -f "$project_root/factorlab.toml" ]; then
    printf '错误：项目根目录缺少 factorlab.toml：%s\n' "$project_root" >&2
    printf '请确认 start.sh 位于 FactorLab 业务项目根目录；如需重建环境，请参考 README.md 的「新环境恢复」一节。\n' >&2
    exit 1
fi

python=$project_root/.venv/bin/python
if [ ! -f "$python" ] || [ ! -x "$python" ]; then
    printf '错误：项目 Python 环境不可用（%s 不存在或不是可执行文件）。\n' "$python" >&2
    printf '请按 README.md 的「新环境恢复」一节，在项目根目录重建 .venv；本脚本不会自动安装依赖，也不会改用全局 Python。\n' >&2
    exit 1
fi

if ! "$python" -I -c 'import sys; sys.dont_write_bytecode = True; import factorlab, fastapi, uvicorn' >/dev/null 2>&1; then
    printf '错误：项目 Python 环境缺少运行依赖（需要能导入 factorlab、fastapi 和 uvicorn）。\n' >&2
    printf '请按 README.md 的「新环境恢复」一节，在项目根目录重建 .venv 并核对 wheel 摘要；本脚本不会自动安装依赖。\n' >&2
    exit 1
fi

if [ "$port_seen" -eq 1 ]; then
    exec "$python" -I -m factorlab studio --project "$project_root" --port "$port"
else
    exec "$python" -I -m factorlab studio --project "$project_root"
fi
