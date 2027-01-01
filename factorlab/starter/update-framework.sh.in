#!/bin/sh
set -u

usage_name=${0##*/}

usage_error() {
    printf '错误：%s\n' "$1" >&2
    printf '用法：%s --wheel PATH [--offline]\n' "$usage_name" >&2
    exit 2
}

show_help() {
    printf '%s\n' \
        "用法：$usage_name --wheel PATH [--offline]" \
        "      $usage_name --help" \
        "" \
        "使用同目录的本地 wheel 升级当前 FactorLab 业务项目的框架。" \
        "" \
        "选项：" \
        "  --wheel PATH  指定本地框架 wheel；同目录必须存在 <wheel>.sha256 摘要文件" \
        "  --offline     安装依赖时只使用本机缓存" \
        "  --help        显示本帮助并退出" \
        "" \
        "说明：" \
        "  - 仅支持 --wheel PATH、--offline 和 --help；不接受 --wheel=PATH、--project、重复参数、位置参数、-- 或 -h。" \
        "  - 升级前请先停止 Studio 和所有写入进程（停服），不要在运行中升级。" \
        "  - 只接受本地 wheel 与同目录的 <wheel>.sha256 摘要文件；摘要只用于核对文件一致性，不是签名。" \
        "  - 拒绝安装与当前相同版本或更低版本（降级），只允许严格升版。" \
        "  - 升级前自动备份到项目内 .factorlab/backups/；升级失败会回滚，修复问题后可再次运行恢复。" \
        "  - 脚本不会修改模型调用开关，也不会自动执行 factorlab run；升级后先运行 .venv/bin/factorlab check，再自行运行 .venv/bin/factorlab run，然后可用 ./start.sh 启动 Studio。" \
        "  - 历史运行需使用备份中的旧环境和旧 wheel 核对。"
}

wheel=
wheel_seen=0
offline=0
offline_seen=0
help_seen=0
total_args=$#
while [ $# -gt 0 ]; do
    case $1 in
        --help)
            help_seen=1
            shift
            ;;
        --offline)
            [ "$offline_seen" -eq 0 ] || usage_error "选项 --offline 只能指定一次"
            offline_seen=1
            offline=1
            shift
            ;;
        --wheel)
            [ "$wheel_seen" -eq 0 ] || usage_error "选项 --wheel 只能指定一次"
            [ $# -ge 2 ] || usage_error "选项 --wheel 缺少路径值"
            case $2 in
                --*) usage_error "选项 --wheel 缺少路径值" ;;
            esac
            [ -n "$2" ] || usage_error "选项 --wheel 的路径不能为空"
            wheel=$2
            wheel_seen=1
            shift 2
            ;;
        --wheel=*)
            usage_error "不支持 --wheel=PATH 写法，请使用 --wheel PATH"
            ;;
        --)
            usage_error "不支持 -- 参数分隔符"
            ;;
        *)
            usage_error "不支持的参数：$1（只允许 --wheel PATH、--offline 和 --help）"
            ;;
    esac
done

if [ "$help_seen" -eq 1 ]; then
    [ "$total_args" -eq 1 ] || usage_error "选项 --help 不能与其它参数同时使用"
    show_help
    exit 0
fi
[ "$wheel_seen" -eq 1 ] || usage_error "必须通过 --wheel PATH 指定本地 wheel"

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
    printf '错误：无法定位更新脚本所在目录。\n' >&2
    exit 1
fi

if [ ! -f "$project_root/factorlab.toml" ]; then
    printf '错误：项目根目录缺少 factorlab.toml。\n' >&2
    printf '请确认 update-framework.sh 位于 FactorLab 业务项目根目录；如需重建环境，请参考 README.md 的「新环境恢复」一节。\n' >&2
    exit 1
fi

python=$project_root/.venv/bin/python
local_dir=$project_root/.factorlab
journal=$local_dir/upgrade-journal.json
if [ -f "$journal" ] && [ ! -L "$journal" ] && [ ! -L "$local_dir" ]; then
    # Only the in-flight transaction has a second link to this exact journal.
    for stage in "$local_dir"/.upgrade-stage-????????; do
        [ ! -L "$stage" ] && [ ! -L "$stage/switching.json" ] &&
            [ "$stage/switching.json" -ef "$journal" ] || continue
        saved=$stage/old-venv
        if [ -L "$saved" ] || [ -L "$saved/bin" ]; then
            printf '错误：旧环境路径不安全，请保留升级现场。\n' >&2
            exit 1
        fi
        if [ -d "$saved" ]; then
            python=$saved/bin/python
        fi
        break
    done
fi
if [ ! -f "$python" ] || [ ! -x "$python" ]; then
    printf '错误：项目 Python 环境不可用（.venv/bin/python 不存在或不是可执行文件）。\n' >&2
    printf '请按 README.md 的「新环境恢复」一节，在项目根目录重建 .venv；本脚本不会自动安装依赖，也不会改用全局 Python。\n' >&2
    exit 1
fi

if ! "$python" -I -B -c 'import factorlab, fastapi, uvicorn' >/dev/null 2>&1; then
    printf '错误：项目 Python 环境缺少运行依赖（需要能导入 factorlab、fastapi 和 uvicorn）。\n' >&2
    printf '请按 README.md 的「新环境恢复」一节，在项目根目录重建 .venv 并核对 wheel 摘要；本脚本不会自动安装依赖。\n' >&2
    exit 1
fi

if ! "$python" -I -B -c 'import factorlab.update_framework' >/dev/null 2>&1; then
    printf '错误：当前项目环境中的框架版本不支持自动升级。\n' >&2
    printf '请按 README.md 的手动升级说明操作：停止服务后按「新环境恢复」步骤换装已核对的新 wheel。\n' >&2
    exit 1
fi

resolve_path() {
    _path=$1
    case $_path in
        /*) ;;
        *)
            _cwd=$(pwd -P) || return 1
            _path=$_cwd/$_path
            ;;
    esac
    _resolved=
    _rest=$_path
    while [ -n "$_rest" ]; do
        case $_rest in
            */*) _part=${_rest%%/*}; _rest=${_rest#*/} ;;
            *) _part=$_rest; _rest= ;;
        esac
        case $_part in
            ''|.) ;;
            ..)
                case $_resolved in
                    */*) _resolved=${_resolved%/*} ;;
                    *) _resolved= ;;
                esac
                ;;
            *) _resolved=$_resolved/$_part ;;
        esac
    done
    [ -n "$_resolved" ] || _resolved=/
    wheel_abs=$_resolved
}
if ! resolve_path "$wheel"; then
    printf '错误：无法确定当前工作目录，不能解析 --wheel 路径。\n' >&2
    exit 1
fi

if [ "$offline" -eq 1 ]; then
    exec "$python" -I -B -m factorlab.update_framework --project "$project_root" --wheel "$wheel_abs" --offline
else
    exec "$python" -I -B -m factorlab.update_framework --project "$project_root" --wheel "$wheel_abs"
fi
