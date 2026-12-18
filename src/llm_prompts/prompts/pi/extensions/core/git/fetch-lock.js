// Makes each git fetch wait for the per-repository fetch lock the Python fetchers hold. Keep it free of pi, Claude Code and node: imports: every I/O goes through the runners given to withFetchLock.

/** @typedef {{ code: number, out: string }} Ran */

/** Seconds to wait for the lock before fetching without it, as the Python fetchers' git timeout. */
const WAIT_SECONDS = 30;

/** Takes `fai-fetch.lock` in the git common dir with flock, as `git/fetch/lock.py` does, polling every 50 ms up to the wait. Then runs git with the rest of the arguments, with or without the lock, and exits with its code. */
const HOLDER = `import fcntl, os, signal, subprocess, sys, time
wait, args = float(sys.argv[1]), sys.argv[2:]
handle = None
try:
    found = subprocess.run(["git", "rev-parse", "--git-common-dir"], capture_output=True, text=True)
    if found.returncode:
        raise OSError
    handle = open(os.path.join(os.path.abspath(found.stdout.strip()), "fai-fetch.lock"), "a")
    deadline = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
except OSError:
    pass
child = subprocess.Popen(["git", *args])
signal.signal(signal.SIGTERM, lambda *_: child.terminate())
sys.exit(child.wait())
`;

/**
 * A git runner that runs each `git fetch` under the repository's fetch lock, and every other command as it is. The fetch still runs when the lock cannot be taken in time or python3 is missing.
 * @param {(cwd: string, args: string[], signal?: AbortSignal) => Promise<Ran>} git Runs git and never throws.
 * @param {(cwd: string, argv: string[], signal?: AbortSignal) => Promise<Ran>} exec Runs a command and never throws.
 * @param {{ waitSeconds?: number }} [options]
 */
export function withFetchLock(git, exec, { waitSeconds = WAIT_SECONDS } = {}) {
	/** @type {Promise<boolean> | undefined} */
	let usable;
	/** Whether python3 can take the lock, checked once. */
	const hasPython = () => (usable ??= exec(".", ["python3", "-c", "import fcntl"]).then((ran) => ran.code === 0, () => false));
	return /** @param {string} cwd @param {string[]} args @param {AbortSignal} [signal] */ async (cwd, args, signal) => {
		if (args[0] !== "fetch" || !(await hasPython())) return git(cwd, args, signal);
		return exec(cwd, ["python3", "-c", HOLDER, String(waitSeconds), ...args], signal);
	};
}
