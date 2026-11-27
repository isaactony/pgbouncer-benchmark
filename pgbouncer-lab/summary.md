| Test | Clients | Direct TPS | PgBouncer TPS | Direct latency | PgBouncer latency |
|---|---|---|---|---|---|
| T1_persistent | 10 | 26,438 | 12,923 | 0.38 ms | 0.77 ms |
| T1_persistent | 50 | 23,909 | 11,397 | 2.09 ms | 4.39 ms |
| T2_reconnect | 10 | 150 | 217 | 66.50 ms | 46.05 ms |
| T2_reconnect | 50 | 143 | 218 | 349.22 ms | 229.58 ms |
| T3_many_clients | 200 | failed | 11,031 | failed | 18.13 ms |
| T3_many_clients | 500 | failed | 9,770 | failed | 51.18 ms |
| T3_many_clients | 1000 | failed | 9,173 | failed | 109.01 ms |

T4 direct: backends=90.0, pg_mem_mb=974.0, tps=20,804

T4 pgbouncer: backends=20.0, pg_mem_mb=873.0, tps=11,147
