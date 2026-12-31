import os
import signal
import fcntl
import time
import subprocess
from typing import List, Optional

MAX_BYTES_PER_READ = 1024
SLEEP_BETWEEN_READS = 0.1
MAX_READS_AFTER_EXIT = 1024


class Result:
    timeout: int
    exit_code: int
    stdout: str
    stderr: str

    def __init__(self, timeout, exit_code, stdout, stderr):
        self.timeout = timeout
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr


def set_nonblocking(reader):
    fd = reader.fileno()
    fl = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, fl | os.O_NONBLOCK)


def save_output(saved: List[bytes], tail: bytearray, data: Optional[bytes], max_output_size: int):
    """
    Saves the first max_output_size bytes of a stream in saved, and the last
    max_output_size bytes after them in tail.
    """
    # data may be None if the stream is closed. Without this check,
    # test_close_output fails.
    if data is None:
        return
    if sum(len(b) for b in saved) < max_output_size:
        saved.append(data)
    else:
        tail += data
        del tail[:-max_output_size]


def run(
    args: List[str],
    timeout_seconds: int = 15,
    max_output_size: int = 2048,
    env = None,
    cwd: str | None = None
) -> Result:
    """
    Runs the given program with arguments. After the timeout elapses, kills the process
    and all other processes in the process group. Captures at most max_output_size bytes
    of stdout and stderr each, and discards any output beyond that. If the program
    exits before the timeout, it also keeps the last max_output_size bytes, where the
    tests print their end marker (see end_marker.py).
    """
    p = subprocess.Popen(
        args,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        bufsize=MAX_BYTES_PER_READ,
        cwd=cwd
    )
    set_nonblocking(p.stdout)
    set_nonblocking(p.stderr)

    process_group_id = os.getpgid(p.pid)

    # We sleep for 0.1 seconds in each iteration.
    max_iterations = timeout_seconds * 10
    stdout_saved_bytes = []
    stderr_saved_bytes = []
    stdout_tail = bytearray()
    stderr_tail = bytearray()

    for _ in range(max_iterations):
        save_output(stdout_saved_bytes, stdout_tail, p.stdout.read(MAX_BYTES_PER_READ), max_output_size)
        save_output(stderr_saved_bytes, stderr_tail, p.stderr.read(MAX_BYTES_PER_READ), max_output_size)
        exit_code = p.poll()
        if exit_code is not None:
            break
        time.sleep(SLEEP_BETWEEN_READS)

    try:
        # Kills the process group. Without this line, test_fork_once fails.
        os.killpg(process_group_id, signal.SIGKILL)
    except ProcessLookupError:
        pass

    timeout = exit_code is None
    exit_code = exit_code if exit_code is not None else -1
    if timeout:
        stdout_tail.clear()
        stderr_tail.clear()
    else:
        # A program that writes quickly and then exits leaves output in the
        # pipes that the loop above did not read. Read it, or the end marker is lost.
        for _ in range(MAX_READS_AFTER_EXIT):
            this_stdout_read = p.stdout.read(MAX_BYTES_PER_READ)
            this_stderr_read = p.stderr.read(MAX_BYTES_PER_READ)
            if not this_stdout_read and not this_stderr_read:
                break
            save_output(stdout_saved_bytes, stdout_tail, this_stdout_read, max_output_size)
            save_output(stderr_saved_bytes, stderr_tail, this_stderr_read, max_output_size)
    stdout = (b"".join(stdout_saved_bytes) + stdout_tail).decode("utf-8", errors="ignore")
    stderr = (b"".join(stderr_saved_bytes) + stderr_tail).decode("utf-8", errors="ignore")
    return Result(timeout=timeout, exit_code=exit_code, stdout=stdout, stderr=stderr)
