import os
from pathlib import Path
import subprocess
import sys
import tempfile
import importlib.util
import json

from libraries import expand


def limit_windows(process, memory):
    import win32api
    import win32job as job
    group = job.CreateJobObject(None, "")
    info = job.QueryInformationJobObject(group, job.JobObjectExtendedLimitInformation)
    basic = info["BasicLimitInformation"]
    basic["LimitFlags"] = (job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE |
                           job.JOB_OBJECT_LIMIT_PROCESS_MEMORY |
                           job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS)
    basic["ActiveProcessLimit"] = 1
    info["ProcessMemoryLimit"] = memory << 20
    job.SetInformationJobObject(group, job.JobObjectExtendedLimitInformation, info)
    handle = win32api.OpenProcess(0x0101, False, process.pid)  # SET_QUOTA | TERMINATE
    try:
        job.AssignProcessToJobObject(group, handle)
    finally:
        handle.Close()
    return group


def calculate(code, libraries="math"):
    if not isinstance(code, str) or not 0 < len(code) <= 4096:
        return "Error: expected 1 to 4096 characters"
    allowed = expand(libraries)
    heavy = any(p.startswith(("numpy", "scipy")) for p in allowed)
    memory, timeout = (512, 8) if heavy else (128, 3)
    paths = []
    if heavy:
        for name in ("numpy", "scipy"):
            spec = importlib.util.find_spec(name)
            if spec and spec.origin:
                paths.append(str(Path(spec.origin).parent.parent))
    args = [sys.executable, "-I", "-S", "-B", "-X", "utf8",
            str(Path(__file__).with_name("worker.py").resolve()), str(memory)]
    windows = os.name == "nt"
    env = {"SYSTEMROOT": os.environ["SYSTEMROOT"]} if windows else {}
    env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    with tempfile.TemporaryDirectory() as cwd, subprocess.Popen(
        args, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW if windows else 0,
    ) as proc:
        group = None
        try:
            # Child cannot see any model input until limits are installed.
            if windows:
                group = limit_windows(proc, memory)
            payload = json.dumps([code, libraries, paths]).encode()
            out, err = proc.communicate(payload, timeout=timeout)
            result = (err if proc.returncode else out).decode("utf-8", "replace").strip()
            return result[:4096] or ("Error: resource limit" if proc.returncode else "No output. Use print().")
        except subprocess.TimeoutExpired:
            return "Error: time limit"
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if group is not None:
                group.Close()
