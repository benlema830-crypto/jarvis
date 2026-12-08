"""End a process and everything it started, quickly.

Windows' own taskkill takes about twenty seconds for every call on this PC, even one with nothing to end
(measured 2026-12-07: 19.6 to 23.3 seconds, against 0.09 here). So "stop" on a running command, an agent session,
a terminal task or an away job's test run each sat that long before anything happened. This does the same job
through psutil.
"""
import os

import psutil


def _end(family, wait):
    for process in family:
        try:
            process.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(family, timeout=wait)


def kill_tree(pid, wait=5):
    """The process with this id and every process under it. One already gone is not an error. Only a process this
    program started itself is ended: a wrong or reused id never takes down something else."""
    try:
        parent = psutil.Process(pid)
        if parent.ppid() != os.getpid():
            return
        family = parent.children(recursive=True) + [parent]
    except psutil.Error:
        return
    _end(family, wait)


def kill_named(name, wait=5):
    """Every process whose program file has this name ("hyperhdr.exe")."""
    name = name.casefold()
    family = []
    for process in psutil.process_iter(["name"]):
        try:
            if (process.info["name"] or "").casefold() == name:
                family.append(process)
        except psutil.Error:
            continue
    _end(family, wait)
