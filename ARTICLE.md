# PgBouncer: Does Connection Pooling Really Help? I Measured It

*I put PgBouncer in front of PostgreSQL on a €13.50 server and ran the same tests with it and without it. It made my database twice as slow, and it also kept it running when plain PostgreSQL gave up.*

---

If you've spent any time around PostgreSQL, you've heard this advice:

> "Just put PgBouncer in front of it."

It gets repeated so often that it sounds like a rule. But I'd never seen anyone show **what actually happens** when you do it. How much faster is it? Is it ever slower? And when does it stop mattering?

So I rented a small server, set up PostgreSQL and PgBouncer side by side, and hit both with the same workloads. Some results were what I expected. A couple surprised me.

---

## First, what problem is PgBouncer solving?

Every time an application connects to PostgreSQL, Postgres **starts a whole new process** just for that connection. That process has to start up, check the password, allocate memory, and then sit there until the application disconnects.

That's fine when you have 10 connections. It's a problem when you have 500.

Think of PostgreSQL as a restaurant kitchen with a limited number of cooks. By default, it has room for **100 connections** (`max_connections = 100`). When customer number 101 walks in, they don't get a table. They get turned away at the door.

**PgBouncer is the host at the front of the restaurant.** Customers talk to the host, not the kitchen. The host keeps a small, fixed team of cooks (say 20) busy, and **hands each order to whichever cook is free**. If every cook is busy, customers wait in a short queue instead of being sent home.

That's the theory. Here's what it looked like in practice.

---

## The setup

### The server

I used a **Contabo Cloud VPS Plus 4**. It's a budget virtual server, which is exactly the kind of machine a lot of small teams and side projects run on.

| | |
|---|---|
| CPU | 4 vCPU (AMD EPYC, shared with other customers) |
| RAM | 8 GB |
| Disk | 150 GB NVMe |
| OS | Ubuntu 24.04 LTS |
| Location | Europe |
| Price | €13.50/month |

![Server specs](images/terminal/server-specs.png)

Before installing anything, I locked the server down. I turned off password logins (SSH keys only), turned on the UFW firewall so only SSH gets in, and installed fail2ban to block repeated login failures.

That wasn't paranoia. Fail2ban had **already recorded failed login attempts from bots** within the first hour the server existed. A fresh server on the internet gets probed almost immediately.

![Hardening checks](images/terminal/hardening.png)

### PostgreSQL 17

I installed PostgreSQL 17 from the official PostgreSQL repository and tuned it for the server's 8 GB of RAM. It only listens on `localhost`, so the database is never exposed to the internet.

![PostgreSQL and PgBouncer versions](images/terminal/versions.png)

```ini
# /etc/postgresql/17/main/conf.d/10-tuning.conf
listen_addresses = 'localhost'   # never exposed to the internet
max_connections = 100            # the default, left alone on purpose
shared_buffers = 2GB             # ~25% of RAM for Postgres's own cache
effective_cache_size = 6GB       # tells the planner how much the OS caches
work_mem = 16MB
maintenance_work_mem = 512MB
random_page_cost = 1.1           # NVMe: random reads are cheap
effective_io_concurrency = 200
max_wal_size = 4GB
checkpoint_completion_target = 0.9
password_encryption = scram-sha-256
```

I left `max_connections` at the default 100 on purpose. That's what most real servers run with, and it's the limit PgBouncer is supposed to save you from.

### PgBouncer 1.26

PgBouncer sits on port **6432**, and PostgreSQL stays on its usual **5432**. So the only difference between "with PgBouncer" and "without" is which port the client connects to.

```ini
# /etc/pgbouncer/pgbouncer.ini
[databases]
benchdb = host=127.0.0.1 port=5432 dbname=benchdb

[pgbouncer]
listen_addr = 127.0.0.1
listen_port = 6432
auth_type = scram-sha-256
auth_file = /etc/pgbouncer/userlist.txt
pool_mode = transaction    # lend a connection out for one transaction, then take it back
default_pool_size = 20     # the "20 cooks"
max_client_conn = 2000     # how many customers the host will let in
```

In plain English: **up to 2,000 clients can connect to PgBouncer, and PgBouncer shares 20 real PostgreSQL connections among them.**

> **A gotcha I hit:** by default, the PgBouncer service can't keep enough connections open for thousands of clients. Each connection counts as an "open file", and the default limit is too low. Raising it took a small systemd override with `LimitNOFILE=10000`.

### How I tested it

I used **pgbench**, the benchmarking tool that ships with PostgreSQL. It creates a test database (I used 5 million rows, about 755 MB) and then fires queries at it from as many simulated clients as you ask for.

Each query was a single, very fast lookup by ID. That was deliberate: when the query itself takes almost no time, **what's left is mostly the cost of handling connections**, and connection handling is what I wanted to measure.

Every test ran **three times for 20 seconds**, and I used the middle result. I measured:

- **TPS (transactions per second):** how much work got done. Higher is better.
- **Latency:** how long each transaction took. Lower is better.

---

## Test 1: an app that connects once and stays connected

**Real-world equivalent:** a typical web backend (Django, Rails, Spring, Node) that opens a handful of connections at startup and reuses them all day.

I expected PgBouncer to make little difference here. **It made things worse.**

![Test 1 throughput](images/01-persistent-tps.png)

With 10 clients, going straight to PostgreSQL handled **26,438 transactions per second**. Through PgBouncer, it handled **12,923**, less than half.

Latency told the same story. Every query took about twice as long:

![Test 1 latency](images/06-persistent-latency.png)

**Why?** Every query now takes a detour. Instead of *app → PostgreSQL*, it goes *app → PgBouncer → PostgreSQL → PgBouncer → app*. PgBouncer also runs as a **single process on a single CPU core**, and on this 4-core server it was competing for CPU with everything else:

![top during a PgBouncer run](images/terminal/top-pgbouncer.png)

In that snapshot, PgBouncer is using about half a core, just passing messages back and forth.

To be fair to PgBouncer, my queries were tiny, so that detour was a big share of each one. The extra cost was only about **0.4 milliseconds per query**. If your real queries take 20 ms, you'd barely notice it. It's still a real cost, though, and you get nothing in return if your app already manages its connections well.

**Takeaway:** if your app already keeps a small set of long-lived connections, PgBouncer isn't doing anything useful. It's just in the way.

---

## Test 2: an app that reconnects for every query

**Real-world equivalent:** PHP scripts, serverless functions (AWS Lambda and similar), cron jobs, or anything that goes *connect → run one query → disconnect*, over and over.

This is where PgBouncer is supposed to shine. Opening a PostgreSQL connection is expensive, and PgBouncer keeps connections open so you don't pay that cost every time.

![Test 2 throughput](images/02-reconnect-tps.png)

It did help: **217 transactions per second instead of 150**, about **45% faster**.

But look at those numbers next to Test 1. We went from **26,000** per second to around **200**. Reconnecting for every query is brutally slow either way, and PgBouncer only took the edge off.

![Reconnect timings](images/terminal/reconnect.png)

The reason surprised me: **passwords.** Modern PostgreSQL uses `scram-sha-256` authentication, which is *deliberately* slow so that stolen passwords are hard to crack. Every new connection has to go through it. Opening a connection directly cost about **26 ms**, and PgBouncer only brought that down to about **18 ms**, because PgBouncer **still has to check the password of every client that connects to it**. What it saves you is PostgreSQL starting a brand-new process each time. It can't save you from the login itself.

**Takeaway:** PgBouncer softens the cost of reconnecting, but the real fix is to **stop reconnecting**. Use connection pooling in your app or framework if you can. PgBouncer is a safety net, not a cure.

---

## Test 3: more clients than PostgreSQL allows

**Real-world equivalent:** a traffic spike, an autoscaling group that just launched 20 new app servers, or a fleet of serverless functions all waking up at once.

This is the test where the difference is easy to see.

I threw 200, then 500, then 1,000 clients at the database. Going straight to PostgreSQL, **every single run failed**:

![Direct connection failure at 200 clients](images/terminal/direct-200-error.png)

```
FATAL:  remaining connection slots are reserved for roles with the SUPERUSER attribute
```

That's PostgreSQL's way of saying "we're full." Client number 101 gets an error, and in a real app that error becomes a failed page load for a real user.

Through PgBouncer, **every client was served, and not a single transaction failed**:

![Test 3 throughput](images/03-many-clients-tps.png)

![1000 clients through PgBouncer](images/terminal/pgbouncer-1000-ok.png)

Here's what PgBouncer looked like from the inside while 1,000 clients were hitting it:

![SHOW POOLS during 1000 clients](images/terminal/show-pools.png)

This is my favourite screenshot from the whole experiment:

- **`sv_active = 20`**: only **20 real PostgreSQL connections** were doing all the work
- **`cl_active = 45`**: 45 clients weren't waiting at that moment (running a query or between queries)
- **`cl_waiting = 955`**: the other **955 were waiting in line**, not getting errors

It's exactly the restaurant host from earlier: 20 cooks, 1,000 customers, and nobody gets turned away.

The queue isn't free. As more clients piled in, each one waited longer: about **18 ms** per transaction at 200 clients, rising to about **109 ms** at 1,000. But the database kept doing more than **9,000 transactions per second** throughout. **Slower, but still working, beats an error page.**

**Takeaway:** this is what PgBouncer is for. It turns "too many connections" errors into a short wait.

---

## Test 4: how much work PostgreSQL has to carry

For the last test, I used 90 clients, just under the limit, so both setups would work. Then I looked at what PostgreSQL itself had to carry.

![Backends held](images/05-backends.png)

Without PgBouncer, PostgreSQL ran **90 processes**, one per client. With PgBouncer, it ran **20**. That's **78% fewer** processes to schedule, track and keep in memory.

![PostgreSQL memory](images/04-memory.png)

I expected a big memory saving, because blog posts often talk about each connection costing several megabytes. In this test, the difference was only **about 100 MB** (974 MB vs 873 MB). That's because my simple lookup queries barely used any per-connection memory. Most of what PostgreSQL holds is its shared cache, which is the same either way. With heavier queries (sorting, joining, building hash tables), each connection uses much more memory, and the savings would grow with them.

---

## So… does PgBouncer really help?

**Yes, but only for a certain kind of problem.**

PgBouncer doesn't make PostgreSQL faster. It makes PostgreSQL **able to cope with lots of connections**. If you don't have a connection problem, it's just an extra hop.

Here's how I'd decide:

| Your situation | PgBouncer? | Why |
|---|---|---|
| A few app servers, each with its own connection pool | ❌ Probably not | You'd add latency for no benefit (Test 1) |
| PHP, serverless or scripts that connect per request | ✅ Yes | It softens the reconnect cost, though fixing the app is better (Test 2) |
| Traffic spikes, autoscaling or many app instances | ✅ Definitely | This is where it prevents outages (Test 3) |
| You're tempted to raise `max_connections` to 1,000 | ✅ Use PgBouncer instead | 20 busy connections beat 1,000 idle processes (Tests 3 and 4) |

### One warning before you add it

In **transaction mode** (the mode I tested, and the most useful one), your app doesn't keep the same PostgreSQL connection between transactions. One request might run on connection #3 and the next on connection #17.

That breaks anything that expects the connection to "remember" something:

- `SET` commands that change settings for the session (use `SET LOCAL` inside a transaction instead)
- Temporary tables
- Session-level advisory locks
- `LISTEN/NOTIFY`
- Prepared statements, unless you turn on `max_prepared_statements` (supported since PgBouncer 1.21)

Most modern apps are fine. But **test yours** before you put PgBouncer in production.

---

## What this test doesn't tell you

Every benchmark has blind spots. Here are mine:

- **Everything ran on one small server.** The test tool, PgBouncer and PostgreSQL all shared the same 4 CPU cores. In production, PgBouncer usually runs on the app servers or on its own machine, so Test 1's slowdown would be smaller.
- **The queries were tiny.** That makes PgBouncer's overhead look bigger than it would with real-world queries.
- **The CPUs are shared.** On a budget cloud server, you share CPU time with other customers. Runs varied by up to about 10%, which is small next to the 2× and pass/fail differences, but worth knowing.
- **There was no network in the way.** Everything ran on the same machine. Over a real network, connecting costs even more, which would make PgBouncer look better in Test 2.

---

## Try it yourself

The whole experiment runs on a single cheap VPS:

```bash
# Install PostgreSQL 17 and PgBouncer from the official PostgreSQL repo
sudo apt install -y postgresql-common
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y
sudo apt install -y postgresql-17 pgbouncer

# Create a test database with 5 million rows
createdb benchdb
pgbench -i -s 50 benchdb

# Compare: direct (5432) vs PgBouncer (6432)
pgbench -h 127.0.0.1 -p 5432 -n -S -c 50 -j 4 -T 20 benchdb       # direct
pgbench -h 127.0.0.1 -p 6432 -n -S -c 50 -j 4 -T 20 benchdb       # through PgBouncer
pgbench -h 127.0.0.1 -p 6432 -n -S -c 50 -j 4 -T 20 -C benchdb    # reconnect every transaction
```

The full benchmark script, the raw pgbench output and the code behind every chart are all in this repository: see [`scripts/`](scripts/), [`results/`](results/) and [`config/`](config/).

---

## The bottom line

I went in expecting PgBouncer to make everything faster. It didn't. On a calm day, with an app that keeps its connections open, it was just a middleman, and a slightly slow one.

But databases rarely fail on calm days. They fail when a deploy restarts every app server at once, when a newsletter goes out, or when a hundred serverless functions wake up in the same second. That's exactly the moment plain PostgreSQL started turning clients away at connection 101, while PgBouncer lined up 1,000 of them behind 20 connections and didn't drop a single transaction.

So don't add PgBouncer to make PostgreSQL faster. Add it so PostgreSQL stays up when the crowd shows up. And before you do, look at how your app connects. If it already keeps a small pool open, the best PgBouncer setup might be no PgBouncer at all.
