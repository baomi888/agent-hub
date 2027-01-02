#!/usr/bin/env bash
# 构建平台版 GeoGebra 画板（AiGGB 上游固定提交 + 本仓库成功率加固补丁），
# 输出到生产 nginx `/aiggb/` 伺服目录（默认 <仓库根>/aiggb-dist，对应模板 __APP_DIR__/aiggb-dist）。
#
# 可复现性设计：
#   不依赖个人 fork 分支长期存在。默认拉取上游 gmsjy/aiggb 固定提交 7f8eba1...，
#   应用本仓库 vendor/aiggb/0001-platform-card-reliability.patch（在 fork 6abd202 基础上合入 3D 多模型嵌入分色、交线/交点高亮与线宽收敛），
#   再执行 npm ci && npm run build:platform。
#
# 用法（在服务器上）：
#   bash tools/build-aiggb-platform.sh /opt/agent-hub/aiggb-dist
# 可选环境变量：AIGGB_UPSTREAM_REPO / AIGGB_UPSTREAM_COMMIT / AIGGB_PATCH_FILE
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UPSTREAM_REPO="${AIGGB_UPSTREAM_REPO:-https://github.com/gmsjy/aiggb.git}"
UPSTREAM_COMMIT="${AIGGB_UPSTREAM_COMMIT:-7f8eba17f44064f3fffdf64f6e17d1f4b90bcdfe}"
PATCH_FILE="${AIGGB_PATCH_FILE:-$ROOT/vendor/aiggb/0001-platform-card-reliability.patch}"
TARGET_DIR="${1:-${AIGGB_DIST_DIR:-$ROOT/aiggb-dist}}"

if [ ! -f "$PATCH_FILE" ]; then
  echo "[aiggb] 找不到补丁文件：$PATCH_FILE" >&2
  exit 1
fi

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/aiggb-build.XXXXXX")"
trap 'rm -rf "$WORK_DIR"' EXIT

echo "[aiggb] 拉取上游源码 $UPSTREAM_REPO@$UPSTREAM_COMMIT"
git init -q "$WORK_DIR/src"
git -C "$WORK_DIR/src" remote add origin "$UPSTREAM_REPO"
if ! git -C "$WORK_DIR/src" fetch -q --depth 1 origin "$UPSTREAM_COMMIT"; then
  git -C "$WORK_DIR/src" fetch -q origin
fi
git -C "$WORK_DIR/src" checkout -q --detach "$UPSTREAM_COMMIT"
git -C "$WORK_DIR/src" apply --whitespace=nowarn "$PATCH_FILE"

echo "[aiggb] 安装依赖并执行 build:platform"
(cd "$WORK_DIR/src" && npm ci --no-audit --no-fund && npm run build:platform)

STAGE="$WORK_DIR/dist-stage"
mkdir -p "$STAGE"
cp -a "$WORK_DIR/src/dist-platform/." "$STAGE/"

echo "[aiggb] 发布到 $TARGET_DIR"
mkdir -p "$TARGET_DIR"
# 先覆盖写入新文件，再清理 assets/ 下不再存在的旧哈希产物，避免清空目录造成线上瞬间 404。
cp -a "$STAGE/." "$TARGET_DIR/"
if [ -d "$TARGET_DIR/assets" ] && [ -d "$STAGE/assets" ]; then
  for old in "$TARGET_DIR"/assets/*; do
    [ -e "$old" ] || continue
    base="$(basename "$old")"
    [ -e "$STAGE/assets/$base" ] || rm -f "$old"
  done
fi

echo "[aiggb] 完成：$TARGET_DIR/card.html、$TARGET_DIR/hub.html"
