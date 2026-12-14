// Shared by pi extensions that register with the permission system: looks up its service for a permissions:ready event. Keep it free of pi imports.

const SERVICES_KEY = Symbol.for("@gotgenes/pi-permission-system:session-services");

/**
 * @template T
 * @param {unknown} data the permissions:ready event data
 * @returns {T | undefined}
 */
export function permissionService(data) {
	const { sessionId } = /** @type {{ sessionId: string | null }} */ (data);
	const services = /** @type {Map<string, T> | undefined} */ (/** @type {Record<symbol, unknown>} */ (globalThis)[SERVICES_KEY]);
	return sessionId ? services?.get(sessionId) : undefined;
}
