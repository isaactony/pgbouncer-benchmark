"""Build the article charts from results/results.csv (median of runs). Usage: python scripts/charts.py"""
import csv, statistics, pathlib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = pathlib.Path(__file__).resolve().parent.parent
IMG = ROOT / "images"; IMG.mkdir(exist_ok=True)
SURFACE, INK, INK2, GRID = "#fcfcfb", "#1f1f1e", "#5f5e58", "#e6e5e0"
COLOR = {"direct": "#2a78d6", "pgbouncer": "#eb6834"}
LABEL = {"direct": "Direct to PostgreSQL", "pgbouncer": "Through PgBouncer"}

rows = list(csv.DictReader(open(ROOT / "results" / "results.csv")))

def med(test, mode, clients, field):
    vals = []
    for r in rows:
        if r["test"] == test and r["mode"] == mode and r["clients"] == str(clients):
            try: vals.append(float(r[field]))
            except ValueError: pass
    return statistics.median(vals) if vals else None

def ok(test, mode, clients):
    rs = [r for r in rows if r["test"] == test and r["mode"] == mode and r["clients"] == str(clients)]
    return all(r["status"] == "ok" and float(r["tps"]) > 0 for r in rs)

def style(ax, title, ylabel):
    fig = ax.figure
    fig.patch.set_facecolor(SURFACE); ax.set_facecolor(SURFACE)
    ax.set_title(title, loc="left", color=INK, fontsize=14, fontweight="bold", pad=14)
    ax.set_ylabel(ylabel, color=INK2, fontsize=10)
    for s in ("top", "right", "left"): ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=INK2, length=0)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8); ax.set_axisbelow(True)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))

def grouped(test, clients, field, title, ylabel, fname, note=None, fmt="{:,.0f}"):
    fig, ax = plt.subplots(figsize=(8, 4.6), dpi=160)
    w = 0.36
    xs = range(len(clients))
    ymax = 0; fails = []
    for i, mode in enumerate(("direct", "pgbouncer")):
        for x, c in zip(xs, clients):
            v = med(test, mode, c, field) if ok(test, mode, c) else None
            pos = x + (i - 0.5) * (w + 0.03)
            if v is None:
                fails.append(pos)
                continue
            ymax = max(ymax, v)
            ax.bar(pos, v, w, color=COLOR[mode], edgecolor=SURFACE, linewidth=2)
            ax.text(pos, v, fmt.format(v), ha="center", va="bottom", color=INK, fontsize=9)
    ax.set_xticks(list(xs), [f"{c} clients" for c in clients])
    ax.set_ylim(0, ymax * 1.15 if ymax else 1)
    ax.set_xlim(-0.75, len(clients) - 0.25)
    for pos in fails:
        ax.text(pos, ymax * 0.03, "✕\nfailed:\ntoo many\nclients", ha="center", va="bottom",
                color=INK, fontsize=8.5, linespacing=1.2)
    style(ax, title, ylabel)
    handles = [plt.Rectangle((0, 0), 1, 1, color=COLOR[m]) for m in COLOR]
    ax.legend(handles, [LABEL[m] for m in COLOR], frameon=False, loc="upper right", labelcolor=INK)
    if note:
        fig.text(0.01, 0.01, note, color=INK2, fontsize=8)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(IMG / fname, facecolor=SURFACE); plt.close(fig)

NOTE = "pg-lab-01 · Contabo Cloud VPS Plus 4 (4 vCPU, 8 GB) · PostgreSQL 17.12 · PgBouncer 1.26.1 · pgbench -S, scale 50, 20 s × 3 runs (median)"
grouped("T1_persistent", [10, 50], "tps", "Test 1 · Long-lived connections: PgBouncer adds overhead",
        "Transactions per second (higher is better)", "01-persistent-tps.png", NOTE)
grouped("T2_reconnect", [10, 50], "tps", "Test 2 · New connection per transaction",
        "Transactions per second (higher is better)", "02-reconnect-tps.png", NOTE)
grouped("T3_many_clients", [200, 500, 1000], "tps", "Test 3 · More clients than max_connections (100)",
        "Transactions per second (higher is better)", "03-many-clients-tps.png", NOTE)
grouped("T4_memory", [90], "pg_mem_mb", "Test 4 · PostgreSQL memory with 90 busy clients",
        "PostgreSQL memory, MB (PSS, lower is better)", "04-memory.png", NOTE)
grouped("T4_memory", [90], "backends_peak", "Test 4 · Server connections PostgreSQL had to hold",
        "Client backends inside PostgreSQL", "05-backends.png", NOTE)
grouped("T1_persistent", [10, 50], "latency_ms", "Test 1 · Average latency, long-lived connections",
        "Milliseconds (lower is better)", "06-persistent-latency.png", NOTE, fmt="{:.2f} ms")

# summary table (markdown) for the article
out = ["| Test | Clients | Direct TPS | PgBouncer TPS | Direct latency | PgBouncer latency |", "|---|---|---|---|---|---|"]
for t, cs in (("T1_persistent", [10, 50]), ("T2_reconnect", [10, 50]), ("T3_many_clients", [200, 500, 1000])):
    for c in cs:
        cell = lambda m, f, fmt: (fmt.format(med(t, m, c, f)) if ok(t, m, c) and med(t, m, c, f) is not None else "failed")
        out.append(f"| {t} | {c} | {cell('direct','tps','{:,.0f}')} | {cell('pgbouncer','tps','{:,.0f}')} | "
                   f"{cell('direct','latency_ms','{:.2f} ms')} | {cell('pgbouncer','latency_ms','{:.2f} ms')} |")
for m in ("direct", "pgbouncer"):
    out.append(f"\nT4 {m}: backends={med('T4_memory', m, 90, 'backends_peak')}, pg_mem_mb={med('T4_memory', m, 90, 'pg_mem_mb')}, tps={med('T4_memory', m, 90, 'tps'):,.0f}")
(ROOT / "results" / "summary.md").write_text("\n".join(out) + "\n")
print("\n".join(out))
