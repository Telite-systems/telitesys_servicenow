"""Compare a running container with what its Compose files say now. Reads two JSON files, changes nothing.

    compose_compare.py config.json inspect.json image.json service

Prints one line per difference, without any values of environment variables. Exit code 0: same, 1: different, 2: cannot tell.
"""

import json
import re
import sys

config, inspect, image = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:4])
want, have, base = config["services"][sys.argv[4]], inspect[0], image[0]["Config"]
host, run = have["HostConfig"], have["Config"]
differences, unknown = [], []


def same(name, now, then, show=True):
    if now != then:
        differences.append(f"{name}: files say {now}, running with {then}" if show else f"{name}: different")


def seconds(raw):
    if raw is None:
        return 0
    if isinstance(raw, int):
        return raw
    units = {"h": 3600e9, "m": 60e9, "s": 1e9, "ms": 1e6, "us": 1e3, "ns": 1}
    return int(sum(float(n) * units[u] for n, u in re.findall(r"([\d.]+)(ms|us|ns|h|m|s)", raw)))


def env(pairs):
    return dict((p.split("=", 1) + [""])[:2] for p in pairs or [])


def check_environment(value):
    now, then = {**env(base.get("Env")), **{k: v or "" for k, v in value.items()}}, env(run.get("Env"))
    for name in sorted(set(now) | set(then)):
        if now.get(name) != then.get(name):
            differences.append(f"environment {name}: " + ("only in the files" if name not in then else "only in the running container" if name not in now else "another value"))


def check_ports(value):
    now = sorted((f"{p['target']}/{p.get('protocol', 'tcp')}", p.get("host_ip", ""), str(p.get("published", ""))) for p in value)
    then = sorted((k, b["HostIp"], b["HostPort"]) for k, bs in (host.get("PortBindings") or {}).items() for b in bs or [])
    same("ports", now, then)


def check_volumes(value):
    prefix = config["name"]
    names = {k: v.get("name", f"{prefix}_{k}") for k, v in (config.get("volumes") or {}).items()}
    now = sorted((v["type"], names.get(v.get("source"), v.get("source", "")), v["target"], bool(v.get("read_only"))) for v in value)
    then = sorted((m["Type"], m.get("Name") or m.get("Source", ""), m["Destination"], not m["RW"]) for m in have["Mounts"])
    same("mounts", now, [t for t in then if t[0] != "tmpfs"])


def check_networks(value):
    names = {k: v.get("name") for k, v in config.get("networks", {}).items()}
    same("networks", sorted(names.get(n, n) for n in value), sorted(have["NetworkSettings"]["Networks"]))


def check_healthcheck(value):
    then = run.get("Healthcheck") or {}
    if value.get("disable"):
        return same("health check", ["NONE"], then.get("Test"))
    test = value.get("test")
    same("health check", test if isinstance(test, list) else ["CMD-SHELL", test], then.get("Test"))
    for key, field in (("interval", "Interval"), ("timeout", "Timeout"), ("start_period", "StartPeriod"), ("start_interval", "StartInterval")):
        same(f"health check {key}", seconds(value.get(key)), then.get(field, 0))
    return same("health check retries", value.get("retries", 0), then.get("Retries", 0))


def listed(name, field):
    return lambda value: same(name, sorted(value or []), sorted(host.get(field) or []))


def check_tmpfs(value):
    same("tmpfs", {t.split(":", 1)[0]: (t.split(":", 1) + [""])[1] for t in ([value] if isinstance(value, str) else value)}, host.get("Tmpfs") or {})


def check_labels(value):
    def own(labels):
        return {k: v for k, v in (labels or {}).items() if not k.startswith("com.docker.compose.")}

    same("labels", own({**(base.get("Labels") or {}), **value}), own(run.get("Labels")))


def check_logging(value):
    then = host.get("LogConfig") or {}
    same("logging", (value.get("driver", "json-file"), value.get("options") or {}), (then.get("Type"), then.get("Config") or {}))


def check_deploy(value):
    limits = (value.get("resources") or {}).get("limits") or {}
    if "memory" in limits:
        same("memory limit", int(limits["memory"]), host.get("Memory"))
    if "cpus" in limits:
        same("processor limit", round(float(limits["cpus"]) * 1e9), host.get("NanoCpus"))
    if "pids" in limits:
        same("process limit", int(limits["pids"]), host.get("PidsLimit"))
    unknown.extend(f"deploy.{k}" for k in value if k not in ("resources", "placement") and value[k])


checks = {
    "image": lambda v: same("image", v, run["Image"]),
    "user": lambda v: same("user", v, run.get("User")),
    "read_only": lambda v: same("read-only", bool(v), host.get("ReadonlyRootfs")),
    "restart": lambda v: same("restart", v.split(":")[0], host["RestartPolicy"]["Name"]),
    "command": lambda v: v is None or same("command", v, run.get("Cmd"), show=False),
    "entrypoint": lambda v: v is None or same("entry point", v, run.get("Entrypoint"), show=False),
    "working_dir": lambda v: same("working folder", v, run.get("WorkingDir")),
    "hostname": lambda v: same("host name", v, run.get("Hostname")),
    "init": lambda v: same("init", bool(v), bool(host.get("Init"))),
    "stop_grace_period": lambda v: same("stop time", seconds(v) // 10**9, run.get("StopTimeout")),
    "stop_signal": lambda v: same("stop signal", v, run.get("StopSignal")),
    "mem_limit": lambda v: same("memory limit", int(v), host.get("Memory")),
    "mem_reservation": lambda v: same("memory reservation", int(v), host.get("MemoryReservation")),
    "cpus": lambda v: same("processor limit", round(float(v) * 1e9), host.get("NanoCpus")),
    "pids_limit": lambda v: same("process limit", int(v), host.get("PidsLimit")),
    "cap_drop": listed("dropped rights", "CapDrop"), "cap_add": listed("added rights", "CapAdd"),
    "security_opt": listed("security options", "SecurityOpt"), "extra_hosts": listed("extra hosts", "ExtraHosts"),
    "environment": check_environment, "ports": check_ports, "volumes": check_volumes, "networks": check_networks,
    "healthcheck": check_healthcheck, "tmpfs": check_tmpfs, "labels": check_labels, "logging": check_logging, "deploy": check_deploy,
}
# These say how to build or in which order to start, not how the container runs.
passive = {"build", "depends_on", "profiles", "pull_policy", "expose", "container_name"}
want.setdefault("environment", {})
want.setdefault("volumes", [])
want.setdefault("ports", [])
# Settings that are missing in the files have to be missing in the running container too.
for key, value in {"cap_drop": [], "cap_add": [], "security_opt": [], "extra_hosts": [], "read_only": False, "tmpfs": [], "restart": "no",
                   "user": base.get("User") or "", "labels": {}}.items():
    want.setdefault(key, value)
if "deploy" not in want:
    want.setdefault("mem_limit", 0)
    want.setdefault("cpus", 0)
if "healthcheck" not in want:
    same("health check", base.get("Healthcheck"), run.get("Healthcheck"))
for key, value in want.items():
    if key in checks:
        checks[key](value)
    elif key not in passive and value not in (None, [], {}, "", False):
        unknown.append(key)
for text in differences:
    print("  different   " + text)
for text in unknown:
    print("  not checked " + text)
sys.exit(1 if differences else 2 if unknown else 0)
