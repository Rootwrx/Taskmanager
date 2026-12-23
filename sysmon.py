"""Process data and actions. No Qt here, so it can be tested on its own."""
import os
import signal
from dataclasses import dataclass

import psutil


@dataclass
class Row:
    pid: int
    ppid: int
    name: str
    user: str
    status: str
    cpu: float      # percent of ONE core (htop style)
    mem: int        # resident bytes
    threads: int
    nice: int
    disk: float     # bytes per second
    command: str
    proc: psutil.Process
    depth: int = 0


class Sampler:
    def __init__(self):
        self._procs = {}   # pid -> psutil.Process (kept so cpu_percent has history)
        self._io = {}      # pid -> total bytes at the previous sample

    def sample(self, interval):
        rows, alive, io_now = [], {}, {}
        for pid in psutil.pids():
            try:
                p = self._procs.get(pid)
                if p is None or not p.is_running():   # new process, or PID reused
                    p = psutil.Process(pid)
                    self._io.pop(pid, None)
                with p.oneshot():
                    a = p.as_dict(["ppid", "name", "username", "status", "memory_info",
                                   "num_threads", "nice", "cmdline", "io_counters"])
                    cpu = p.cpu_percent(None)
                disk = 0.0
                if a["io_counters"]:
                    total = a["io_counters"].read_bytes + a["io_counters"].write_bytes
                    io_now[pid] = total
                    if pid in self._io and interval > 0:
                        disk = max(0, total - self._io[pid]) / interval
                alive[pid] = p
                rows.append(Row(
                    pid, a["ppid"] or 0, a["name"] or "?", a["username"] or "?",
                    a["status"] or "?", cpu,
                    a["memory_info"].rss if a["memory_info"] else 0,
                    a["num_threads"] or 0, a["nice"] or 0, disk,
                    " ".join(a["cmdline"] or []), p))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        self._procs, self._io = alive, io_now
        return rows


def arrange(rows, key, reverse=False, text="", tree=False):
    """Filter and sort rows. In tree mode, children follow their parent."""
    text = text.strip().lower()

    def matches(r):
        return (not text or text in r.name.lower() or text in r.command.lower()
                or text in r.user.lower() or text == str(r.pid))

    def order(items):
        return sorted(items, key=lambda r: (getattr(r, key).lower()
                      if isinstance(getattr(r, key), str) else getattr(r, key)),
                      reverse=reverse)

    if not tree:
        for r in rows:
            r.depth = 0
        return order([r for r in rows if matches(r)])

    by_pid = {r.pid: r for r in rows}
    keep = set()
    for r in rows:
        if matches(r):              # keep matches and all their ancestors
            node = r
            while node and node.pid not in keep:
                keep.add(node.pid)
                node = by_pid.get(node.ppid)
    children = {}
    for r in rows:
        if r.pid in keep:
            parent = r.ppid if r.ppid in keep and r.ppid != r.pid else None
            children.setdefault(parent, []).append(r)
    out, seen = [], set()
    stack = [(r, 0) for r in reversed(order(children.get(None, [])))]
    while stack:
        r, depth = stack.pop()
        if r.pid in seen:
            continue
        seen.add(r.pid)
        r.depth = depth
        out.append(r)
        stack.extend((c, depth + 1) for c in reversed(order(children.get(r.pid, []))))
    return out


def with_descendants(procs):
    """The given processes plus all their children, deepest first."""
    found = {}
    for p in procs:
        try:
            for c in reversed(p.children(recursive=True)):
                found.setdefault(c.pid, c)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    for p in procs:
        found.setdefault(p.pid, p)
    found.pop(os.getpid(), None)
    return list(found.values())


def thread_ids(p):
    try:
        return [t.id for t in p.threads()] or [p.pid]
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return [p.pid]


def _apply(procs, action):
    """Run action on each process. Returns (denied_processes, error_messages)."""
    denied, errors = [], []
    for p in procs:
        try:
            if p.is_running():       # also guards against PID reuse
                action(p)
        except (psutil.AccessDenied, PermissionError):
            denied.append(p)
        except (psutil.NoSuchProcess, ProcessLookupError):
            pass
        except OSError as e:
            errors.append(f"PID {p.pid}: {e}")
    return denied, errors


def send_signal(procs, sig):
    return _apply(procs, lambda p: p.send_signal(sig))


def set_nice(procs, value):
    def action(p):   # Linux keeps niceness per thread
        for tid in thread_ids(p):
            os.setpriority(os.PRIO_PROCESS, tid, value)
    return _apply(procs, action)


def set_affinity(procs, cpus):
    def action(p):
        for tid in thread_ids(p):
            os.sched_setaffinity(tid, cpus)
    return _apply(procs, action)


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


SIGNALS = [s for s in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGABRT,
                       signal.SIGKILL, signal.SIGUSR1, signal.SIGUSR2,
                       signal.SIGTERM, signal.SIGCONT, signal.SIGSTOP)]
