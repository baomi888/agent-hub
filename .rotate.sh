#!/bin/bash
# 磁盘轮换：保留最近 3 天的每日备份 + 最近 3 个构建备份
set -u
cd /root || exit 1

# 1) backups/ 下 YYYY-MM-DD 形式的每日备份，只留 3 天
find /root/backups -maxdepth 1 -type d -regextype posix-extended \
     -regex '.*/[0-9]{4}-[0-9]{2}-[0-9]{2}' -mtime +3 -exec rm -rf {} + 2>/dev/null

# 2) .bak-next-* / .next-bak-* 构建备份，只留最新 3 个
ls -dt /root/.bak-next* /root/.next-bak* 2>/dev/null | tail -n +4 | while read -r d; do
  rm -rf "$d"
done

# 3) 部署残留的 tarball
rm -f /root/main.tar.gz /tmp/main.tar.gz 2>/dev/null

echo "[$(date '+%F %T')] rotate done, free: $(df -h / | awk 'NR==2{print $4}')"
