#!/usr/bin/env bash
# PgBouncer vs direct PostgreSQL benchmark — pg-lab-01 (Contabo Cloud VPS Plus 4)
# Runs on the server. Writes results.csv + raw logs to ~/pgbouncer-lab/
set -u
export PATH=/usr/lib/postgresql/17/bin:$PATH
ulimit -n 10000
OUT=~/pgbouncer-lab; mkdir -p "$OUT/raw"; cd "$OUT"
DUR=${DUR:-20}; RUNS=${RUNS:-3}
CSV=results.csv
echo "test,mode,clients,reconnect,run,tps,latency_ms,failed,status,backends_peak,pg_mem_mb" > "$CSV"

port() { [ "$1" = direct ] && echo 5432 || echo 6432; }

# Sum PSS (proportional memory) of all postgres processes, in MB
pg_mem() { for p in $(pgrep -x postgres); do cat /proc/$p/smaps_rollup 2>/dev/null; done | awk '/^Pss:/{s+=$2} END{printf "%.0f", s/1024}'; }
backends() { psql -h 127.0.0.1 -p 5432 -U bench -d benchdb -Atc "select count(*) from pg_stat_activity where backend_type='client backend'" 2>/dev/null || echo NA; }

run() { # test mode clients reconnect(0/1) run#
  local t=$1 m=$2 c=$3 r=$4 n=$5 j=4 extra=""
  [ "$c" -lt 4 ] && j=$c
  [ "$r" = 1 ] && extra="-C"
  local log="raw/${t}_${m}_c${c}_C${r}_r${n}.log"
  # sample backends + memory halfway through the run
  ( sleep $((DUR/2)); echo "$(backends) $(pg_mem)" > "$log.sample" ) &
  pgbench -h 127.0.0.1 -p "$(port "$m")" -U bench -n -S -c "$c" -j "$j" -T "$DUR" $extra benchdb > "$log" 2>&1
  local rc=$?; wait
  local tps lat failed status samp
  tps=$(grep -m1 -oP '^tps = \K[0-9.]+' "$log" || echo 0)
  lat=$(grep -m1 -oP 'latency average = \K[0-9.]+' "$log" || echo NA)
  failed=$(grep -m1 -oP 'number of failed transactions: \K[0-9]+' "$log" || echo NA)
  if [ $rc -eq 0 ]; then status=ok; else status="error:$(grep -m1 -oiE 'too many clients|sorry|FATAL[^\"]*' "$log" | head -c 60 | tr ',' ' ')"; fi
  samp=$(cat "$log.sample" 2>/dev/null || echo "NA NA")
  echo "$t,$m,$c,$r,$n,$tps,$lat,$failed,$status,${samp% *},${samp#* }" | tee -a "$CSV"
}

pgbench -h 127.0.0.1 -p 5432 -U bench -n -S -c 8 -j 4 -T 15 benchdb >/dev/null 2>&1  # warm-up

for n in $(seq 1 "$RUNS"); do
  for m in direct pgbouncer; do
    # Test 1: few long-lived connections
    for c in 10 50; do run T1_persistent "$m" "$c" 0 "$n"; done
    # Test 2: new connection per transaction
    for c in 10 50; do run T2_reconnect "$m" "$c" 1 "$n"; done
    # Test 3: many clients (above max_connections=100)
    for c in 200 500 1000; do run T3_many_clients "$m" "$c" 0 "$n"; done
    # Test 4: memory with 90 busy clients
    run T4_memory "$m" 90 0 "$n"
  done
done
echo "DONE $(date)"
