// Benchmark only: the Agent Zero API adds a system prompt of its own unless a request says no.
// A0 Lite's preset for that provider says no, so pi says the same and both send only their own prompt.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function (pi: ExtensionAPI) {
	pi.on("before_provider_request", (event) => ({ ...event.payload, venice_parameters: { include_venice_system_prompt: false } }));
}
