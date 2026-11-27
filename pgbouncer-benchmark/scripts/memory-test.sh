#!/usr/bin/env bash
# Test 4 (memory), run in isolation: stops PgBouncer for direct runs so its idle
# pool does not count against PostgreSQL, and waits for all client backends to
# close between runs. Appends T4_memory rows to ~/pgbouncer-lab/results.csv.
# Run on the server as root after bench.sh.
set -u
export PATH=/usr/lib/postgresql/17/bin:$PATH
cd ~/pgbouncer-lab
pg_mem() { for p in $(pgrep -x postgres); do cat /proc/$p/smaps_rollup 2>/dev/null; done | awk '/^Pss:/{s+=$2} END{printf "%.0f", s/1024}'; }
q() { psql -h 127.0.0.1 -p 5432 -U bench -d benchdb -Atc "$1"; }
backends() { q "select count(*)-1 from pg_stat_activity where backend_type='client backend'"; }
for n in 1 2 3; do for m in direct pgbouncer; do
  systemctl stop pgbouncer
  until [ "$(backends)" -le 0 ]; do sleep 3; done
  [ $m = pgbouncer ] && systemctl start pgbouncer && sleep 2
  port=5432; [ $m = pgbouncer ] && port=6432
  base=$(pg_mem)
  ( sleep 10; echo "$(backends) $(pg_mem)" > /tmp/s ) &
  pgbench -h 127.0.0.1 -p $port -U bench -n -S -c 90 -j 4 -T 20 benchdb > raw/T4_memory_${m}_r$n.log 2>&1; rc=$?; wait
  tps=$(grep -m1 -oP '^tps = \K[0-9.]+' raw/T4_memory_${m}_r$n.log); lat=$(grep -m1 -oP 'latency average = \K[0-9.]+' raw/T4_memory_${m}_r$n.log)
  read b mem < /tmp/s
  echo "T4_memory,$m,90,0,$n,$tps,$lat,0,$([ $rc = 0 ] && echo ok || echo error),$b,$mem" >> results.csv
  echo "$m run$n: tps=$tps backends=$b mem=${mem}MB (idle before: ${base}MB)"
done; done
systemctl start pgbouncer
