// Runs detached work of a pi extension (a timer, watcher callback or unawaited promise) and drops pi's stale-ctx error, which a captured pi or ctx throws once a reload or session replacement shut the extension down.

const STALE = "is stale after session replacement or reload";

/** @param {unknown} error */
const rethrowUnlessStale = (error) => {
	if (!(error instanceof Error && error.message.includes(STALE))) throw error;
};

/**
 * The callback that runs `work` and drops pi's stale-ctx error, thrown or rejected, rethrowing any other error.
 * @template {unknown[]} A
 * @param {(...args: A) => unknown} work
 * @returns {(...args: A) => void}
 */
export function detach(work) {
	return (...args) => {
		try {
			const result = work(...args);
			if (result instanceof Promise) result.catch(rethrowUnlessStale);
		} catch (error) {
			rethrowUnlessStale(error);
		}
	};
}
