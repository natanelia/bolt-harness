// Each bit describes whether the proposed filter keeps an edge after deleting B.
// Flipping any one bit connects all 16 deterministic membership predicates.
let ac = true
let ab = true
let ba = false
let bb = false

export function flipNeither() { ac = !ac }
export function flipDestination() { ab = !ab }
export function flipOrigin() { ba = !ba }
export function flipBoth() { bb = !bb }

// Evaluate the outputs for the reported map and the independent self-link map.
// "AB AC BA" must leave just "AC". "BB AA AA CB" must leave both copies of "AA".
function accepted() {
  const report = !ab && ac && !ba
  const selfLink = !bb && ac && !ab
  return report && selfLink
}

// A different formulation counts a mismatch in each endpoint class.
function conforms() {
  return !(ab || ba || bb || !ac)
}
export function sound() { return !accepted() || conforms() }
export function complete() { return !conforms() || accepted() }
