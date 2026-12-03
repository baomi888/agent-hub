#!/usr/bin/env bash
# ============================================================
#  知穗 Agent · 阿里云 ECS 一键部署脚本（2 核 2G 优化）
#
#  用法（在服务器上的项目目录里执行）：
#      bash deploy.sh            # 完整部署：环境准备 -> 装依赖 -> 构建 -> 启动
#      bash deploy.sh start      # 只启动
#      bash deploy.sh stop       # 只停止
#      bash deploy.sh restart    # 重启
#      bash deploy.sh status     # 看状态
#      bash deploy.sh logs       # 跟踪日志（Ctrl+C 退出）
#      bash deploy.sh env        # 只生成/检查 .env
#
#  说明：本脚本会自动补齐运行环境（Node >= 20.9、Python >= 3.10），
#        因为 Next.js 16 必须 Node 20+，LangChain 1.x 必须 Python 3.10+。
#  进程：本脚本管三个 —— uvicorn（127.0.0.1:8000）、next start（:3000）、
#        调度 worker（python -m worker.scheduler，独立常驻、不监听端口）。
#        worker 挂了 = 「用户今天没收到提醒」而页面全正常（静默故障），
#        所以 stop/status/logs 都要带着它；见 规范/guides/调度与Agent开发指南.md §2.2。
# ============================================================
set -uo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

BACK_PORT=8000
FRONT_PORT=3000
# 后端 uvicorn worker 数。留空 = 自动探测（见 detect_workers）；
# 显式指定（如 WORKERS=4 bash deploy.sh start）会跳过探测。WORKERS=1 即回退单进程。
WORKERS="${WORKERS:-}"
NODE_WANT_VER="v20.19.0"          # 国内走 npmmirror，比 NodeSource 快且稳
PIP_MIRROR="https://pypi.tuna.tsinghua.edu.cn/simple"

BOLD=$'\033[1m'; CYAN=$'\033[1;36m'; GREEN=$'\033[32m'; YELLOW=$'\033[33m'; RED=$'\033[1;31m'; NC=$'\033[0m'
log()  { printf '\n%s===== %s =====%s\n' "$CYAN" "$*" "$NC"; }
ok()   { printf '  %s[OK]%s %s\n' "$GREEN" "$NC" "$*"; }
warn() { printf '  %s[!]%s %s\n' "$YELLOW" "$NC" "$*"; }
die()  { printf '\n%s[中止]%s %s\n\n' "$RED" "$NC" "$*"; exit 1; }

# ------------------------------------------------------------
# 维护模式开关（2026-12-01）
#   标记文件放在 data/ 下、不进 git：部署期间前端正在 build，此时把
#   站点切成"维护中"，用户看到的是明确提示，不是卡在启动页。
#   ★ 只在本次 deploy 自己开启时才由 trap 关闭：如果管理员手动开着维护
#     跑了一次部署，部署完不能擅自把人家的维护状态关掉。
# ------------------------------------------------------------
MAINTENANCE_SET_BY_DEPLOY=0
maintenance_flag() {
  if [ -n "${MAINTENANCE_FLAG:-}" ]; then printf '%s' "$MAINTENANCE_FLAG"; else printf '%s' "$ROOT/data/maintenance.flag"; fi
}
do_maintenance() {
  local flag action="${1:-status}"
  flag="$(maintenance_flag)"
  case "$action" in
    on)
      mkdir -p "$(dirname "$flag")" || return 1
      printf '%s' "${MAINTENANCE_MESSAGE:-系统正在维护中，我们正在更新服务，请稍后再试。}" > "$flag"
      ok "维护模式已开启（$flag）" ;;
    off)
      rm -f "$flag"
      ok "维护模式已关闭" ;;
    status)
      if [ -f "$flag" ]; then printf '  维护中：是（%s）\n' "$flag"; else printf '  维护中：否\n'; fi ;;
    *)
      printf '%s[用法]%s bash deploy.sh maintenance on|off|status\n' "$RED" "$NC"; return 1 ;;
  esac
}
cleanup_maintenance() {
  if [ "$MAINTENANCE_SET_BY_DEPLOY" = "1" ]; then
    MAINTENANCE_SET_BY_DEPLOY=0
    do_maintenance off
  fi
}
# 异常退出（含 die / Ctrl+C）也要清掉维护标记，否则站点会永久停在维护页
trap cleanup_maintenance EXIT INT TERM

if [ "$(id -u)" = "0" ]; then SUDO=""; else SUDO="sudo"; fi

# 后端 worker 数自动探测。
# 为什么要多进程：单进程只能吃一个核，200 并发实测鉴权吞吐 693 → 1050 RPS、p99 -43%。
# 为什么不能无脑开 4：每个 worker 都要把 langchain + chromadb 全量 import 一遍，
# 常驻约 300MB；这台 2 核 2G 上还跑着 Next.js 和 2G swap，开 4 个会被 OOM Killer 随机杀一个。
detect_workers() {
  local cpu mem_kb mem_gb w
  cpu=$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)
  mem_kb=$(awk '/^MemTotal:/{print $2}' /proc/meminfo 2>/dev/null || echo 2097152)
  mem_gb=$(( mem_kb / 1024 / 1024 ))
  w=$cpu
  if [ "$w" -gt 4 ]; then w=4; fi          # 再多收益递减，先封 4
  if [ "$mem_gb" -lt 3 ] && [ "$w" -gt 2 ]; then w=2; fi   # 小内存机器保命
  if [ "$w" -lt 1 ]; then w=1; fi
  printf '%s' "$w"
}

# ------------------------------------------------------------
# 子命令：stop / status / logs
# ------------------------------------------------------------

# 是否已把三个进程交给 systemd 托管（ops/install-systemd.sh 装完即为 1）。
# ★ 为什么必须先判断：unit 装好之后若这里还用 nohup 再起一份，同一份代码就会出现
#   两个进程抢同一个端口；更麻烦的是 Restart=always 会把刚被 pkill 掉的进程立刻拉
#   回来，两边互相打架，表现成「部署成功但页面 502，日志里两个 pid 交替报错」。
# ★ 判断依据用「unit 是否已 enable」而不是「文件是否存在」：文件拷进去了但没 enable，
#   说明还没打算切换，此时继续走原来的 nohup 路径 —— 打这段补丁前后行为完全一致。
USE_SYSTEMD=0
if command -v systemctl >/dev/null 2>&1 && systemctl is-enabled baomi-backend >/dev/null 2>&1; then
  USE_SYSTEMD=1
fi

do_stop() {
  log "停止服务"
  if [ "$USE_SYSTEMD" = "1" ]; then
    systemctl stop baomi-backend baomi-frontend baomi-worker >/dev/null 2>&1 || true
    ok "三个 unit 已停止（systemd）"
    rm -f /tmp/baomi-back.pid /tmp/baomi-front.pid /tmp/baomi-worker.pid
    return 0
  fi
  pkill -f "uvicorn main:app" >/dev/null 2>&1 && ok "后端已停" || warn "后端本来就没在跑"
  pkill -f "next start"       >/dev/null 2>&1 && ok "前端已停" || warn "前端本来就没在跑"
  pkill -f "next-server"      >/dev/null 2>&1 || true
  # worker 必须一起停：否则重启后新老两个调度进程同时写 data/scheduler.db
  pkill -f "worker.scheduler" >/dev/null 2>&1 && ok "调度 worker 已停" || warn "调度 worker 本来就没在跑"
  rm -f /tmp/baomi-back.pid /tmp/baomi-front.pid /tmp/baomi-worker.pid
}

do_status() {
  log "服务状态"
  local bc fc
  bc=$(curl -s -m 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:${BACK_PORT}/health" 2>/dev/null || echo 000)
  fc=$(curl -s -m 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:${FRONT_PORT}/" 2>/dev/null || echo 000)
  printf '  后端 :%s  ->  HTTP %s\n' "$BACK_PORT" "$bc"
  printf '  前端 :%s  ->  HTTP %s\n' "$FRONT_PORT" "$fc"
  echo "  --- 进程 ---"
  if [ "$USE_SYSTEMD" = "1" ]; then
    # 托管模式下看的是 unit 状态，不是 pid：is-active 会逐行输出 active/failed
    systemctl is-active baomi-backend baomi-frontend baomi-worker
  else
    printf '  后端进程数：%s（uvicorn --workers）\n' "$(pgrep -f "uvicorn main:app" 2>/dev/null | wc -l)"
    pgrep -af "uvicorn main:app" || echo "  (无后端进程)"
    pgrep -af "next start"      || echo "  (无前端进程)"
    pgrep -af "worker.scheduler" || echo "  (无 worker 进程 —— 委托/总结不会自动执行)"
  fi
  echo "  内存："; free -h | head -3
  echo "  磁盘："; df -h "$ROOT" | tail -1
}

do_logs() {
  log "日志（Ctrl+C 退出）"
  if [ "$USE_SYSTEMD" = "1" ]; then
    journalctl -u baomi-backend -u baomi-frontend -u baomi-worker -n 60 -f
    return 0
  fi
  tail -n 60 -F /tmp/baomi-back.log /tmp/baomi-front.log /tmp/baomi-worker.log 2>/dev/null
}

case "${1:-deploy}" in
  stop)    do_stop;   exit 0 ;;
  status)  do_status; exit 0 ;;
  logs)    do_logs;   exit 0 ;;
  restart) do_stop; bash "$0" start; exit 0 ;;
  maintenance) do_maintenance "${2:-status}"; exit 0 ;;
  env)     : ;;                       # 继续往下走到 .env 环节
  start)   SKIP_BUILD=1 ;;
  deploy)  SKIP_BUILD=0; MAINTENANCE_AUTO=1 ;;
  *)       die "未知参数：$1（可用：deploy|start|stop|restart|status|logs|env）" ;;
esac

# ------------------------------------------------------------
# 0. 系统信息 + 网络工具
# ------------------------------------------------------------
log "0. 环境探测"
command -v curl >/dev/null 2>&1 || die "缺少 curl。请先装：sudo dnf install -y curl  或  sudo apt install -y curl"
ok "curl 已就绪"
ARCH="$(uname -m)"
case "$ARCH" in
  x86_64|amd64) NODE_ARCH="x64" ;;
  aarch64|arm64) NODE_ARCH="arm64" ;;
  *) die "不支持的 CPU 架构：$ARCH" ;;
esac
if [ -f /etc/os-release ]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  ok "系统：${PRETTY_NAME:-$ARCH}"
else
  ok "系统：$ARCH"
fi
ok "架构：$ARCH（Node 用 $NODE_ARCH 包）"

# ------------------------------------------------------------
# 1. 补齐 Node（Next.js 16 硬性要求 >= 20.9）
# ------------------------------------------------------------
log "1. 检查 Node.js（Next.js 16 需要 >= 20.9）"
NODE_OK=0
if command -v node >/dev/null 2>&1; then
  NV="$(node -v | sed 's/^v//')"
  NMAJ="${NV%%.*}"
  if [ "${NMAJ:-0}" -ge 20 ] 2>/dev/null; then
    ok "已有 Node v$NV"
    NODE_OK=1
  else
    warn "现有 Node v$NV 太旧，需要升级到 20+"
  fi
else
  warn "未检测到 Node.js"
fi

if [ "$NODE_OK" = "0" ]; then
  echo "  -> 正在从 npmmirror 下载 Node ${NODE_WANT_VER}（约 25MB）…"
  TMP_NODE="/tmp/node-${NODE_WANT_VER}-linux-${NODE_ARCH}.tar.xz"
  if curl -fL --retry 3 --connect-timeout 15 -o "$TMP_NODE" \
      "https://cdn.npmmirror.com/binaries/node/${NODE_WANT_VER}/node-${NODE_WANT_VER}-linux-${NODE_ARCH}.tar.xz"; then
    $SUDO mkdir -p /usr/local
    $SUDO tar -xJf "$TMP_NODE" -C /usr/local --strip-components=1 \
      --exclude=CHANGELOG.md --exclude=LICENSE --exclude=README.md || die "解压 Node 失败"
    rm -f "$TMP_NODE"
    hash -r
    ok "Node 已安装：$(node -v) / npm $(npm -v)"
  else
    die "下载 Node 失败。请手动装 Node 20 后重跑本脚本，例如：
       curl -fsSL https://rpm.nodesource.com/setup_20.x | sudo bash - && sudo dnf install -y nodejs
     或
       curl -fsSL https://deb.nodesource.com/setup_20.x | sudo bash - && sudo apt install -y nodejs"
  fi
fi

# ------------------------------------------------------------
# 2. 补齐 Python（LangChain 1.x 硬性要求 >= 3.10）
# ------------------------------------------------------------
log "2. 检查 Python（LangChain 1.x 需要 >= 3.10）"
pick_py() {
  local c
  for c in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$c" >/dev/null 2>&1; then
      if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' >/dev/null 2>&1; then
        echo "$c"; return 0
      fi
    fi
  done
  return 1
}
PY="$(pick_py || true)"
if [ -z "$PY" ]; then
  warn "没有 >= 3.10 的 Python，尝试用包管理器安装 3.11 …"
  if command -v dnf >/dev/null 2>&1; then
    $SUDO dnf install -y python3.11 python3.11-pip >/dev/null 2>&1 || warn "dnf 安装 python3.11 失败"
  elif command -v yum >/dev/null 2>&1; then
    $SUDO yum install -y python3.11 python3.11-pip >/dev/null 2>&1 || warn "yum 安装 python3.11 失败"
  elif command -v apt-get >/dev/null 2>&1; then
    $SUDO apt-get update -y >/dev/null 2>&1 || true
    $SUDO apt-get install -y python3.11 python3.11-venv >/dev/null 2>&1 || warn "apt 安装 python3.11 失败"
  fi
  hash -r
  PY="$(pick_py || true)"
fi
[ -n "$PY" ] || die "仍找不到 Python >= 3.10。
     阿里云 Linux 3 / CentOS 可执行： sudo dnf install -y python3.11 python3.11-pip
     Ubuntu 可执行：            sudo apt update && sudo apt install -y python3.11 python3.11-venv
     装完再重跑：bash deploy.sh"
ok "使用 $PY（$($PY -V 2>&1)）"

# ------------------------------------------------------------
# 3. 交换分区（2G 内存的保命符，否则 next build 必 OOM）
# ------------------------------------------------------------
log "3. 检查 swap（2 核 2G 必做，否则前端构建会内存溢出）"
if swapon --show 2>/dev/null | grep -q .; then
  ok "swap 已存在："; swapon --show | tail -n +1 | sed 's/^/     /'
else
  warn "没有 swap，创建 2G（约 1 分钟）"
  if $SUDO fallocate -l 2G /swapfile 2>/dev/null || $SUDO dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none; then
    $SUDO chmod 600 /swapfile
    $SUDO mkswap /swapfile >/dev/null
    $SUDO swapon /swapfile
    grep -q '^/swapfile' /etc/fstab 2>/dev/null || echo '/swapfile none swap sw 0 0' | $SUDO tee -a /etc/fstab >/dev/null
    ok "swap 已启用并写入 /etc/fstab"
  else
    warn "创建 swap 失败（不影响继续，但构建有 OOM 风险）"
  fi
fi

# ------------------------------------------------------------
# 4. .env（没有就生成模板并要求填好后再跑）
# ------------------------------------------------------------
log "4. 检查 .env（API Key）"
if [ ! -f .env ]; then
  if [ -f .env.example ]; then
    cp .env.example .env
    printf '\n%s请先填写 API Key，然后重新执行 bash deploy.sh%s\n\n' "$YELLOW" "$NC"
    printf '    nano .env      （或用 vim .env）\n\n'
    printf '  必须填的三项：\n'
    printf '    DEEPSEEK_API_KEY   /  EMBEDDING_API_KEY   /  SERPER_API_KEY\n\n'
    printf '  可选：DEEPSEEK_MODEL、EMBEDDING_MODEL、EMBEDDING_BASE_URL、AMAP_API_KEY\n'
    printf '  （其它项 CHUNK_SIZE / TOP_K / DATA_DIR 等保持默认即可）\n\n'
    exit 0
  else
    die "既没有 .env 也没有 .env.example，无法继续"
  fi
fi
env_val() { grep -E "^[[:space:]]*$1[[:space:]]*=" .env | tail -1 | cut -d= -f2- | tr -d '"'"'"' \r'; }
# 判断一个值是不是"真的密钥"：空值 / 中文占位符 / 常见占位词 / 太短 都不算
# （.env.example 里的占位文本是"在此粘贴你的 xxx_key"，必须能识别出来）
key_ok() {
  local v="$1"
  [ -n "$v" ] || return 1
  printf '%s' "$v" | LC_ALL=C grep -q '[^ -~]' && return 1
  case "$v" in
    *your*|*Your*|*YOUR*|*xxx*|*XXX*|*changeme*|*placeholder*|*填入*|*粘贴*|*替换*) return 1 ;;
  esac
  [ "${#v}" -ge 16 ] || return 1
  return 0
}
# 这三项和后端 core/config.py 的 validate() 保持一致
REQUIRED_KEYS="DEEPSEEK_API_KEY EMBEDDING_API_KEY EMBEDDING_BASE_URL"
MISSING=()
for k in $REQUIRED_KEYS; do key_ok "$(env_val "$k")" || MISSING+=("$k"); done
if [ "${#MISSING[@]}" -gt 0 ]; then
  warn "以下必需项还是空的或占位符：${MISSING[*]}"
  printf '\n  各项含义：\n'
  printf '    DEEPSEEK_API_KEY    DeepSeek 对话密钥\n'
  printf '    EMBEDDING_API_KEY   向量化密钥（阿里百炼 DashScope；DeepSeek 不提供 embedding）\n'
  printf '    EMBEDDING_BASE_URL  向量化服务地址，例：\n'
  printf '                        https://dashscope.aliyuncs.com/compatible-mode/v1\n'
  printf '\n  编辑好 .env 后重新执行： bash deploy.sh\n\n'
  exit 0
fi
ok ".env 关键项已就绪（模型 $(env_val DEEPSEEK_MODEL)）"
for k in SERPER_API_KEY AMAP_API_KEY; do
  key_ok "$(env_val "$k")" || warn "$k 未填 —— 对应的「联网搜索 / 天气」工具会不可用，不影响基本对话"
done
[ "${1:-deploy}" = "env" ] && { ok "只检查 .env，退出"; exit 0; }

# ------------------------------------------------------------
# 5. 后端：venv + 依赖
# ------------------------------------------------------------
log "5. 后端依赖（venv）"
if [ ! -x venv/bin/python ]; then
  if ! "$PY" -m venv venv 2>/tmp/baomi-venv-err.log; then
    warn "venv 创建失败，多半是缺 venv 组件，尝试自动补装 …"
    if command -v apt-get >/dev/null 2>&1; then
      $SUDO apt-get update -y >/dev/null 2>&1 || true
      $SUDO apt-get install -y "${PY}-venv" >/dev/null 2>&1 || $SUDO apt-get install -y python3-venv >/dev/null 2>&1 || true
    elif command -v dnf >/dev/null 2>&1; then
      $SUDO dnf install -y "${PY}-pip" "${PY}-devel" >/dev/null 2>&1 || true
    fi
    hash -r
    "$PY" -m venv venv || {
      echo "  --- venv 报错详情 ---"; cat /tmp/baomi-venv-err.log 2>/dev/null | tail -5
      die "仍无法创建 venv。
     Ubuntu:  sudo apt install -y ${PY}-venv
     CentOS/阿里云Linux: sudo dnf install -y ${PY}-pip ${PY}-devel"
    }
  fi
  ok "venv 已创建（$($PY -V 2>&1)）"
else
  ok "venv 已存在，复用"
fi
# shellcheck disable=SC1091
. venv/bin/activate
python -m pip install -U pip -i "$PIP_MIRROR" -q || warn "升级 pip 失败，继续"
pip install -r requirements.txt -i "$PIP_MIRROR" --no-cache-dir || die "后端依赖安装失败，请把上面的报错发我"
ok "后端依赖安装完成"

# ------------------------------------------------------------
# 6. 前端：依赖 + 生产构建
# ------------------------------------------------------------
if [ "${SKIP_BUILD:-0}" = "1" ] && [ -d frontend/.next ]; then
  log "6. 跳过前端构建（start 模式且已有 .next）"
else
  # 构建前切到维护态：这一步在用户还看得见旧页面时就生效，
# 所以旧前端里的维护弹窗会立刻出现（首次上线这版除外）。
if [ "${MAINTENANCE_AUTO:-0}" = "1" ]; then
  do_maintenance on && MAINTENANCE_SET_BY_DEPLOY=1
fi
log "6. 前端依赖与构建（2G 内存约 3~8 分钟，请耐心等）"
  cd frontend
  if [ -f package-lock.json ]; then
    npm ci --no-audit --no-fund || npm install --no-audit --no-fund || die "前端依赖安装失败"
  else
    npm install --no-audit --no-fund || die "前端依赖安装失败"
  fi
  ok "前端依赖安装完成"
  # ★ 2026-12-03：--max-old-space-size 从 1536 降到 1024，这是线上 OOM 的直接原因。
  #
  #   这台机器只有 1.7G 物理内存 + 7G swap。原来给 Node 1536M 的堆上限等于
  #   "告诉它你可以一直长"，V8 于是迟迟不 GC，堆一路膨胀到把系统内存吃光被 OOM killer
  #   干掉；即使没被杀，也会因为疯狂换页导致 postcss/turbopack 子进程通信超时，
  #   报成 `Node.js subprocess crashed while evaluating loaders [postcss]` ——
  #   看起来像 loader 的 bug，其实是内存压力。
  #
  #   实测（2026-12-03 11:21 那次构建）：上限 1024 时可用内存最低掉到 78MB 但**构建成功**
  #   （DONE_0），构建完立刻回到 1.2G。同一个仓库用 1536 连续失败 3 次。
  #   原理是收紧上限反而逼 V8 更早回收，峰值更低。
  #
  #   ⚠️ 不要再调大。真要调，先加机器内存；加 swap 治不了换页超时。
  NODE_OPTIONS="--max-old-space-size=1024" npm run build || die "前端构建失败，请把上面的报错发我"
  ok "前端构建完成"
  cd "$ROOT"
fi

# ------------------------------------------------------------
# 7. 启动（后台常驻）
# ------------------------------------------------------------
log "7. 启动服务"
do_stop >/dev/null 2>&1 || true

if [ "$USE_SYSTEMD" = "1" ]; then
  # 托管模式：重启交给 systemd，日志走 journald，开机自启与崩溃拉起都不再依赖本脚本。
  systemctl restart baomi-backend baomi-frontend baomi-worker
  ok "三个 unit 已 restart（崩溃/重启由 systemd 兜住）"
else
  # 非托管模式（默认）：nohup 后台常驻，pid 落 /tmp。
  cd "$ROOT"
  # WORKERS 可以直接 export 给脚本，也可以写进 .env（.env 里的值由这里读，
  # 因为 deploy.sh 不像后端那样 load_dotenv）。优先级：环境变量 > .env > 自动探测。
  if [ -z "$WORKERS" ] && [ -f "$ROOT/.env" ]; then
    WORKERS="$(awk -F= '/^WORKERS=/{print $2}' "$ROOT/.env" | tail -1 | tr -d '[:space:]')"
  fi
  if [ -z "$WORKERS" ]; then WORKERS="$(detect_workers)"; fi
  case "$WORKERS" in
    ''|*[!0-9]*) die "WORKERS 必须是正整数，当前是：$WORKERS" ;;
  esac
  if [ "$WORKERS" -lt 1 ]; then die "WORKERS 至少为 1，当前是：$WORKERS"; fi

  # --host 127.0.0.1：后端只监听回环，不对外暴露（鉴权在应用层，但少一层暴露面更稳）。
  # 前端靠 next.config.ts 的 /api/* rewrite 从本机访问它，功能不受影响；
  # 需要临时对外调试时用 `venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 8000` 手动起。
  # --workers N：多进程吃多核。注意 N 个进程各自有独立的进程内状态：
  #   · 每分钟限流已改双层（进程内滑窗 + DB 秒桶），不再随 worker 数放大
  #   · LLM 并发闸仍是每进程一份，全局上限 = N × LLM_MAX_CONCURRENCY
  PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 \
    nohup venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port "$BACK_PORT" \
    --workers "$WORKERS" \
    > /tmp/baomi-back.log 2>&1 &
  echo $! > /tmp/baomi-back.pid
  ok "后端已启动（pid $(cat /tmp/baomi-back.pid)，workers=$WORKERS）"

  cd "$ROOT/frontend"
  PORT="$FRONT_PORT" nohup npm run start > /tmp/baomi-front.log 2>&1 &
  echo $! > /tmp/baomi-front.pid
  cd "$ROOT"
  ok "前端已启动（pid $(cat /tmp/baomi-front.pid)）"

  # 调度 worker：第三个常驻进程（不监听端口）。五个 job（委托投递/重试/日报/补报/清理）
  # 都靠它跑；它没起来 = 页面全正常、用户只是「今天没收到提醒」——最隐蔽的静默故障。
  # 与 web 彻底隔离（总结生成 20~40s 不能拖慢在线问答），见 规范/guides/调度与Agent开发指南.md §2.2。
  PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 \
    nohup venv/bin/python -m worker.scheduler \
    > /tmp/baomi-worker.log 2>&1 &
  echo $! > /tmp/baomi-worker.pid
  ok "调度 worker 已启动（pid $(cat /tmp/baomi-worker.pid)）"
fi

# ------------------------------------------------------------
# 8. 本机防火墙（安全组之外的第二道门，很多人卡在这）
# ------------------------------------------------------------
log "8. 本机防火墙放行"
if command -v firewall-cmd >/dev/null 2>&1 && $SUDO firewall-cmd --state >/dev/null 2>&1; then
  # S-08：只放行前端端口。后端只监听 127.0.0.1，放行 ${BACK_PORT} 是纯多余的暴露面
  # （且会绕过 Next 的同源转发，让 X-Forwarded-For 可伪造）。
  $SUDO firewall-cmd --permanent --add-port=${FRONT_PORT}/tcp >/dev/null 2>&1 || true
  $SUDO firewall-cmd --reload >/dev/null 2>&1 || true
  ok "firewalld 已放行 ${FRONT_PORT}（${BACK_PORT} 仅回环，不放行）"
elif command -v ufw >/dev/null 2>&1 && $SUDO ufw status 2>/dev/null | grep -q "Status: active"; then
  $SUDO ufw allow ${FRONT_PORT}/tcp >/dev/null 2>&1 || true
  ok "ufw 已放行 ${FRONT_PORT}（${BACK_PORT} 仅回环，不放行）"
else
  ok "本机没有启用 firewalld/ufw，无需处理"
fi

# ------------------------------------------------------------
# 9. 自检
# ------------------------------------------------------------
log "9. 启动自检（等 6 秒）"
sleep 6
IP="$(curl -s -m 3 ifconfig.me 2>/dev/null || echo '<你的公网IP>')"
BC=$(curl -s -m 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:${BACK_PORT}/health" 2>/dev/null || echo 000)
FC=$(curl -s -m 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:${FRONT_PORT}/"      2>/dev/null || echo 000)
printf '  后端 /health  -> HTTP %s\n' "$BC"
printf '  前端 /        -> HTTP %s\n' "$FC"
if [ "$USE_SYSTEMD" = "1" ]; then
  WST="$(systemctl is-active baomi-worker 2>/dev/null || true)"
  printf '  调度 worker   -> %s（systemd）\n' "$WST"
  [ "$WST" = "active" ] || warn "调度 worker 不在跑，日志： journalctl -u baomi-worker -n 40"
else
  WPID="$(cat /tmp/baomi-worker.pid 2>/dev/null || true)"
  if [ -n "$WPID" ] && kill -0 "$WPID" 2>/dev/null; then
    printf '  调度 worker   -> 存活（pid %s）\n' "$WPID"
  else
    warn "调度 worker 没活着，日志： tail -20 /tmp/baomi-worker.log"
  fi
fi

echo
if [ "$BC" = "200" ] && [ "$FC" != "000" ]; then
  printf '%s部署成功%s\n\n' "$GREEN" "$NC"
else
  warn "有一个服务没起来，先看日志： bash deploy.sh logs"
fi

# 管理员配置自检（2026-10-30）：ADMIN_* 默认值已从代码里移除，
# .env 不写就没人有管理员权限 —— 表现是「数据看板」入口和 /dashboard 一起消失，
# 看起来像账号被降级，其实是配置缺失。见《部署说明》第十七节。
ADMIN_CONF="$(grep -E '^[[:space:]]*ADMIN_(UIDS|USERNAMES)[[:space:]]*=' "$ROOT/.env" 2>/dev/null | grep -vE '=[[:space:]]*$' || true)"
if [ -z "$ADMIN_CONF" ]; then
  warn "没有配置管理员（.env 里 ADMIN_UIDS / ADMIN_USERNAMES 都是空）"
  printf '  后果：数据看板、调度手动触发、指标导出全部不可用\n'
  printf '  恢复：在 .env 追加一行 ADMIN_USERNAMES=<你的用户名>\n'
  printf '        然后 bash deploy.sh restart（只改 .env 不需要重新构建前端）\n'
else
  printf '  管理员配置 -> %s\n' "$(printf '%s' "$ADMIN_CONF" | tr '\n' ' ')"
fi

cat <<EOF

============================================================
 访问地址
   前端： http://${IP}:${FRONT_PORT}
   后端： 只监听 127.0.0.1:${BACK_PORT}（不对外，前端经 /api/* 转发访问）
         服务器上自测： curl -s http://127.0.0.1:${BACK_PORT}/health

 常用命令
   bash deploy.sh status    看状态（后端/前端/worker 三进程）
   bash deploy.sh logs      看日志（后端/前端/worker）
   bash deploy.sh restart   重启
   bash deploy.sh stop      停止

 还打不开？按顺序查这三件事
   1) 阿里云控制台 -> 安全组 -> 入方向，只放行 ${FRONT_PORT} 即可（授权对象 0.0.0.0/0）
      ${BACK_PORT} 不需要放行：后端已改为只监听回环，公网访问不到它
   2) 确认实例有公网带宽 / 已绑定弹性公网 IP
   3) 看日志：tail -50 /tmp/baomi-front.log
   4) worker 没起来时页面正常、但委托/总结不会自动执行：tail -20 /tmp/baomi-worker.log
============================================================
EOF
