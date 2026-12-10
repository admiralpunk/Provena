// k6 load test for agent recall: GET /claims with a text query, as the context hook sends it.
//   PROVENA_URL=http://127.0.0.1:8000 PROVENA_API_KEY=... PROVENA_SCOPE_ID=... k6 run recall.js
import http from "k6/http";
import { check } from "k6";

const words = "deploy staging database cache queue worker billing invoice login token schema migration index replica backup metrics alert latency budget release branch review test coverage lint docker cluster region bucket topic schedule owner team policy secret rotate".split(" ");

// Closed loop by default: VUS users each send the next recall as soon as the last returns,
// which finds the throughput ceiling. Set RATE for an open model (recalls per second
// regardless of response time), closer to agents that recall once per prompt.
const duration = __ENV.DURATION || "60s";
const scenario = __ENV.RATE
  ? { executor: "constant-arrival-rate", rate: Number(__ENV.RATE), timeUnit: "1s", duration, preAllocatedVUs: Number(__ENV.VUS || 100), maxVUs: Number(__ENV.VUS || 100) }
  : { executor: "constant-vus", vus: Number(__ENV.VUS || 100), duration };

export const options = {
  scenarios: { recall: scenario },
  summaryTrendStats: ["avg", "med", "p(90)", "p(95)", "p(99)", "max"],
};

function question() {
  const pick = () => words[Math.floor(Math.random() * words.length)];
  return `how do we handle ${pick()} ${pick()} for the ${pick()}`;
}

export default function () {
  const url = `${__ENV.PROVENA_URL}/claims?scope_id=${__ENV.PROVENA_SCOPE_ID}&limit=5&q=${encodeURIComponent(question())}`;
  const response = http.get(url, { headers: { "X-API-Key": __ENV.PROVENA_API_KEY }, tags: { name: "recall" } });
  check(response, { "status 200": r => r.status === 200, "5 claims": r => r.status === 200 && r.json("claims").length === 5 });
}
