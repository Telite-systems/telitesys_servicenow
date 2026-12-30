#!/usr/bin/env python3
"""Measure the app with many signed-in people at once. Standard library only.

    python scripts/load_test.py --base http://127.0.0.1:8010 --password-env LOAD_PASSWORD

Uses the companies made by "flask seed-load". Every person keeps one session, waits a
short, repeatable time between pages, and checks that no other company's data appears.
Times are measured by the client, so they include the network and the queue at the server.
"""

import argparse
import http.client
import json
import os
import random
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from html import unescape
from urllib.parse import urlencode, urlsplit

# name, weight, roles that use it (user numbers inside each company), path
PAGES = [("today", 12, None, ""), ("job list", 18, "ops", "service/"), ("job list, one state", 8, "ops", "service/?state=ready"), ("job list, page 5", 3, "ops", "service/?state=all&page=5"),
         ("job", 24, "ops", None), ("search", 8, "ops", "search?q=LD-00{n:04d}"), ("customer search", 6, "desk", "customers/?q=Load+Customer+{n}"), ("collections", 6, "desk", "money/collections"),
         ("balances", 3, "desk", "money/balances"), ("stock", 4, "ops", "stock/items"), ("reports", 3, "boss", "reports"), ("record a collection", 5, "desk", None)]
GROUPS = {"boss": [1, 2, 3, 4], "desk": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], "ops": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]}


class Person:
    def __init__(self, args, number):
        self.args, self.random = args, random.Random(number)
        self.company, self.user = number % args.tenants + 1, number // args.tenants % 10 + 1
        self.slug, self.cookies = f"load-{self.company}", {}
        parts = urlsplit(args.base)
        kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        self.http, self.jobs, self.times, self.problems = kind(parts.hostname, parts.port, timeout=60), [], [], Counter()

    def ask(self, method, path, data=None, name=None):
        headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items()), "Referer": self.args.base + "/"}
        if data is not None:
            data, headers["Content-Type"] = urlencode(data), "application/x-www-form-urlencoded"
        start = time.perf_counter()
        try:
            self.http.request(method, path, data, headers)
            reply = self.http.getresponse()
        except http.client.RemoteDisconnected:  # the server closed an idle connection; browsers reconnect too
            self.http.close()
            self.http.request(method, path, data, headers)
            reply = self.http.getresponse()
        body = reply.read().decode("utf-8", "replace")
        took = (time.perf_counter() - start) * 1000
        for value in reply.headers.get_all("Set-Cookie") or []:
            k, _, v = value.split(";")[0].partition("=")
            self.cookies[k] = v
        if name:
            self.times.append((name, took))
            if reply.status >= 400:
                self.problems[f"{name}: {reply.status}"] += 1
            if set(re.findall(r"/t/(load-\d+)/", body)) - {self.slug} or re.search(r"Load Company (\d+)", body) and set(re.findall(r"Load Company (\d+)", body)) != {str(self.company)}:
                self.problems["SAW ANOTHER COMPANY"] += 1
        return reply, body

    def hidden(self, html, form):
        block = re.search(rf'<form[^>]*id="{form}".*?</form>', html, re.DOTALL)
        return [(k, unescape(v)) for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', block.group())] if block else None

    def login(self):
        _, html = self.ask("GET", "/login")
        data = [*self.hidden(html, "login"), ("email", f"user{self.user}@{self.slug}.example.com"), ("password", os.environ[self.args.password_env])]
        reply, _ = self.ask("POST", "/login", data)
        if reply.status != 302 or "/login" in reply.headers["Location"]:
            sys.exit(f"user{self.user}@{self.slug} could not sign in ({reply.status})")
        _, html = self.ask("GET", f"/t/{self.slug}/service/?state=all")
        self.http.close()  # signing everyone in takes a while; start with a fresh connection
        self.jobs = sorted(set(re.findall(r"/service/jobs/(\d+)", html)))

    def step(self):
        choices = [p for p in PAGES if p[2] is None or self.user in GROUPS[p[2]]]
        name, _, _, path = self.random.choices(choices, [p[1] for p in choices])[0]
        root = f"/t/{self.slug}/"
        if name == "job":
            self.ask("GET", f"{root}service/jobs/{self.random.choice(self.jobs)}", name=name)
        elif name == "record a collection":
            self.collect(root, name)
        else:
            self.ask("GET", root + path.format(n=self.random.randrange(1, 1900)), name=name)

    def collect(self, root, name):
        _, html = self.ask("GET", f"{root}customers/?q=Load+Customer+{self.random.randrange(1, 1900)}", name="customer search")
        found = re.search(r"/customers/(\d+)", html)
        if not found:
            return
        _, html = self.ask("GET", f"{root}money/collections/new?customer_id={found.group(1)}", name="collection form")
        data, branch = self.hidden(html, "receipt"), re.search(r'name="branch_id".*?<option value="(\d+)"', html, re.DOTALL) or re.search(r'name="branch_id" value="(\d+)"', html)
        if data is None:
            return
        fields = dict(data) | {"amount": "10", "method": "upi", "reference": "LOAD"} | ({"branch_id": branch.group(1)} if branch else {})
        self.ask("POST", f"{root}money/collections/new", list(fields.items()), name=name)

    def run(self, stop, gate):
        gate.wait()
        while time.monotonic() < stop[0]:
            self.step()
            time.sleep(self.random.uniform(0.5, 1.5) * self.args.think)


def percentile(values, p):
    return round(sorted(values)[min(len(values) - 1, int(len(values) * p / 100))], 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--password-env", default="LOAD_PASSWORD")
    parser.add_argument("--sessions", type=int, default=50)
    parser.add_argument("--tenants", type=int, default=10)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--warmup", type=int, default=10, help="seconds left out of the times; problems still count")
    parser.add_argument("--think", type=float, default=1.0, help="average seconds between pages for one person")
    parser.add_argument("--target", type=float, default=500, help="p95 target in milliseconds")
    parser.add_argument("--json", help="write the result here as well")
    args = parser.parse_args()
    people = [Person(args, n) for n in range(args.sessions)]
    for person in people:
        person.login()
    stop, gate = [0], threading.Barrier(len(people) + 1)
    threads = [threading.Thread(target=p.run, args=(stop, gate)) for p in people]
    for t in threads:
        t.start()
    stop[0] = time.monotonic() + args.warmup + args.seconds
    gate.wait()
    time.sleep(args.warmup)
    for p in people:  # everyone starts at the same instant; measure once that has settled
        p.times.clear()
    for t in threads:
        t.join()
    by, problems = defaultdict(list), Counter()
    for p in people:
        problems.update(p.problems)
        for name, took in p.times:
            by[name].append(took)
    everything = [t for v in by.values() for t in v]
    out = {"sessions": args.sessions, "seconds": args.seconds, "think": args.think, "requests": len(everything), "per_second": round(len(everything) / args.seconds, 1), "problems": dict(problems),
           "all": {f"p{q}": percentile(everything, q) for q in (50, 95, 99)}, "pages": {k: {"count": len(v), **{f"p{q}": percentile(v, q) for q in (50, 95, 99)}} for k, v in sorted(by.items())}}
    print(f"{out['requests']} requests, {out['per_second']} a second, {sum(problems.values())} problems {dict(problems) or ''}")
    print(f"{'page':<24}{'count':>7}{'p50':>9}{'p95':>9}{'p99':>9}")
    for name, row in [("ALL", {"count": len(everything), **out["all"]}), *out["pages"].items()]:
        print(f"{name:<24}{row['count']:>7}{row['p50']:>9}{row['p95']:>9}{row['p99']:>9}")
    if args.json:
        with open(args.json, "w") as handle:
            json.dump(out, handle, indent=1)
    sys.exit(0 if out["all"]["p95"] < args.target and not problems else 1)


if __name__ == "__main__":
    main()
