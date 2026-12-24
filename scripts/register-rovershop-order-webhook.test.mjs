// node --test scripts/register-rovershop-order-webhook.test.mjs
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const SCRIPT = fileURLToPath(new URL("./register-rovershop-order-webhook.mjs", import.meta.url));
const SECRET = ["fixture", "order", "webhook", "value"].join("-");
const STRAPI = "http://strapi.test";
const TARGET = `${STRAPI}/api/webhooks/saleor-order-created`;

/** Runs the script against a fake Saleor and returns what it sent and printed. */
async function register(existing) {
	const mutations = [];
	const server = createServer((request, response) => {
		let raw = "";
		request.on("data", (chunk) => (raw += chunk));
		request.on("end", () => {
			const { query, variables } = JSON.parse(raw);
			let data;
			if (query.includes("tokenCreate")) data = { tokenCreate: { token: "t", errors: [] } };
			else if (query.includes("webhookCreate") || query.includes("webhookUpdate")) {
				const key = query.includes("webhookCreate") ? "webhookCreate" : "webhookUpdate";
				mutations.push({ key, input: variables.input });
				data = { [key]: { webhook: { id: "W1", targetUrl: TARGET }, errors: [] } };
			} else if (query.includes("apps(")) {
				data = { apps: { edges: [{ node: { id: "A1", name: "rovershop-vendor-dashboard" } }] } };
			} else data = { app: { webhooks: existing } };
			response.end(JSON.stringify({ data }));
		});
	});
	await new Promise((done) => server.listen(0, "127.0.0.1", done));
	const child = spawn(process.execPath, [SCRIPT], {
		env: {
			SALEOR_API_URL: `http://127.0.0.1:${server.address().port}/graphql/`,
			SALEOR_ADMIN_EMAIL: "test@rovermail.ai",
			SALEOR_ADMIN_PASSWORD: "x",
			STRAPI_API_URL: STRAPI,
			SALEOR_ORDER_WEBHOOK_SECRET: SECRET,
		},
	});
	let output = "";
	child.stdout.on("data", (chunk) => (output += chunk));
	child.stderr.on("data", (chunk) => (output += chunk));
	const code = await new Promise((done) => child.on("close", done));
	server.close();
	assert.equal(code, 0, output);
	assert.ok(!output.includes(SECRET), "the secret was printed");
	return { mutations, output };
}

const header = (input) => JSON.parse(input.customHeaders ?? "{}")["x-roverstore-webhook-secret"];

test("a new webhook carries the header Strapi authenticates", async () => {
	const { mutations } = await register([]);
	assert.equal(mutations[0].key, "webhookCreate");
	assert.equal(header(mutations[0].input), SECRET);
});

test("an existing webhook gets the header, so a rotated secret reaches Strapi", async () => {
	const { mutations } = await register([{ id: "W1", name: "rovershop-order-created", targetUrl: TARGET }]);
	assert.equal(mutations[0].key, "webhookUpdate");
	assert.equal(header(mutations[0].input), SECRET);
});

test("the header is never pointed at an unexpected target", async () => {
	const { mutations, output } = await register([
		{ id: "W1", name: "rovershop-order-created", targetUrl: "https://elsewhere.invalid/hook" },
	]);
	assert.equal(mutations[0].input.customHeaders, undefined);
	assert.match(output, /header NOT set/);
});
