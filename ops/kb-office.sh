#!/bin/bash
# KB_PREVIEW_SOFFICE adapter. Unpacked Ubuntu LO runtime lives outside the application.
set -eu
doc=${!#}
case "$doc" in
  */input.pptx|*/input.ppt|*/input.docx|*/input.doc) ;;
  *) exit 2 ;;
esac
root=${KB_OFFICE_RUNTIME:-/opt/zhisui-office}
dest=$(dirname "$doc")
test "$(awk '/MemAvailable/ {print $2}' /proc/meminfo)" -gt 552960
systemd-run --quiet --wait --pipe --collect \
  -p DynamicUser=yes -p PrivateNetwork=yes -p ProtectHome=yes -p PrivateDevices=yes \
  -p NoNewPrivileges=yes -p ProtectSystem=strict -p MemoryMax=384M -p MemorySwapMax=0 \
  -p CPUQuota=80% -p RuntimeMaxSec=50 -p TasksMax=64 -p LimitFSIZE=100M \
  -p TemporaryFileSystem=/tmp:size=160M,mode=1777 \
  -p "BindReadOnlyPaths=$root/usr/lib/libreoffice:/usr/lib/libreoffice" \
  -p "BindReadOnlyPaths=$root/etc/libreoffice:/etc/libreoffice" \
  -p "BindReadOnlyPaths=$root/usr/share/libreoffice:/usr/share/libreoffice" \
  -p "BindReadOnlyPaths=$root/usr/lib/x86_64-linux-gnu:/opt/lo-libs" \
  -p "BindReadOnlyPaths=$root/usr/share/fonts:/usr/share/fonts" \
  -p "BindReadOnlyPaths=$doc:/tmp/input.${doc##*.}" \
  -E LD_LIBRARY_PATH=/opt/lo-libs -E HOME=/tmp \
  /bin/sh -ec '/usr/lib/libreoffice/program/soffice -env:UserInstallation=file:///tmp/profile --headless --convert-to pdf --outdir /tmp /tmp/input.* >&2; cat /tmp/input.pdf' > "$dest/input.pdf"
