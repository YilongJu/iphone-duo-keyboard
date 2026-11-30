#!/usr/bin/env bash
# Dummy WSL job for the governor test: a busy loop pinned to core 31 that writes a heartbeat line
# about every second. Usage: wsl_busy.sh HEARTBEAT_FILE PGID_FILE SECONDS
# A gap in the heartbeat times shows that the governor stopped the process group.
heartbeat="$1"; pgid_file="$2"; seconds="$3"
ps -o pgid= -p $$ | tr -d ' ' > "$pgid_file"
exec taskset -c 31 bash -c '
end=$(( $(date +%s) + '"$seconds"' ))
while [ "$(date +%s)" -lt "$end" ]; do
  date +%H:%M:%S.%3N >> "'"$heartbeat"'"
  s=$(date +%s); while [ "$(date +%s)" = "$s" ]; do :; done
done'
