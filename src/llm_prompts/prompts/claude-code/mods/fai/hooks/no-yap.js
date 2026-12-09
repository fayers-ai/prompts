// Adds the no-yap state to the prompt that turns the mode on or off, so the model keeps the mode the user sets with "use no-yap" or "stop no-yap".
import { noYapState, noYapSwitch } from '../core/no-yap.js'

let mode
let told

/** The prompt event with the no-yap state added to its context when the prompt changes the mode. */
export function addNoYapState(e) {
  mode = noYapSwitch(e.text) ?? mode
  if (mode === undefined || mode === told) return e
  told = mode
  return { ...e, context: [...(e.context ?? []), noYapState(mode)] }
}
