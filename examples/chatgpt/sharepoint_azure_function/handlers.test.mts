import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test, type TestContext } from "node:test";
import { HttpRequest } from "@azure/functions";
import { retrieveFiles } from "./solution_one_file_retrieval.mjs";
import { preprocess } from "./solution_two_preprocessing.mjs";

Object.assign(process.env, {
    TENANT_ID: "tenant",
    CLIENT_ID: "client",
    MICROSOFT_PROVIDER_AUTHENTICATION_SECRET: "fake & secret",
    OPENAI_API_KEY: "fixture",
    OPENAI_BASE_URL: "https://api.openai.com/v1",
});

function request(query: Record<string, string> = {}) {
    return new HttpRequest({
        method: "POST",
        url: "http://localhost/",
        headers: { authorization: "Bearer user-token" },
        query,
        body: { string: JSON.stringify({ searchTerm: "report", query: "Which quarter?" }) },
    });
}

const graph = "https://graph.microsoft.com/v1.0";
const drive = `${graph}/drives/D/items`;
const token = "https://login.microsoftonline.com/tenant/oauth2/v2.0/token";
const completions = "https://api.openai.com/v1/chat/completions";

type Route = Response | ((request: Request) => Promise<Response>);

function mockServices(t: TestContext, names: string[], routes: Record<string, Route>) {
    const hits = names.map((name, i) => ({
        rank: names.length - i,
        resource: {
            "@odata.type": "#microsoft.graph.driveItem", name, id: String(i),
            parentReference: { driveId: "D" }, webUrl: `https://example.org/a b/${i}`,
        },
    }));
    const requests: Request[] = [];
    t.mock.method(globalThis, "fetch", async (input: string | Request, init?: RequestInit) => {
        const req = new Request(input, init);
        requests.push(req);
        if (req.url.startsWith(graph)) assert.equal(req.headers.get("authorization"), "Bearer graph-token");
        const route = routes[req.url];
        if (route) return typeof route === "function" ? route(req) : route;
        if (req.url === token) return Response.json({ access_token: "graph-token" });
        if (req.url === `${graph}/search/query`) {
            return Response.json({ value: [{ hitsContainers: [{ hits, total: hits.length }] }] });
        }
        assert.fail(`Unexpected request: ${req.url}`);
    });
    return requests;
}

test("exchanges the assertion, searches as the user and preserves binary bytes and metadata", async (t) => {
    const requests = mockServices(t, ["report.bin"], {
        [`${drive}/0/content`]: new Response(new Uint8Array([0, 255, 128])),
        [`${drive}/0`]: Response.json({ name: "original.bin", file: { mimeType: "application/octet-stream" } }),
    });
    assert.deepEqual(await retrieveFiles(request({ searchTerm: "quarter" })), {
        status: 200,
        jsonBody: { openaiFileResponse: [{ name: "original.bin", mime_type: "application/octet-stream", content: "AP+A" }] },
    });
    const [identity, search] = requests;
    assert.equal(identity.method, "POST");
    assert.match(identity.headers.get("content-type") ?? "", /application\/x-www-form-urlencoded/);
    assert.deepEqual(Object.fromEntries(new URLSearchParams(await identity.text())), {
        client_id: "client", client_secret: "fake & secret", assertion: "user-token",
        grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer",
        requested_token_use: "on_behalf_of", scope: "https://graph.microsoft.com/.default",
    });
    assert.equal(search.method, "POST");
    assert.deepEqual(await search.json(), {
        requests: [{ entityTypes: ["driveItem"], query: { queryString: "quarter" }, from: 0, size: 10 }],
    });
});

// A single page with a text layer, including a byte-accurate cross-reference table.
function pdf() {
    const stream = "BT /F1 12 Tf 10 50 Td (Quarter three) Tj ET";
    const objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
    ];
    let data = "%PDF-1.4\n";
    let xref = "xref\n0 6\n0000000000 65535 f \n";
    for (const [i, object] of objects.entries()) {
        xref += `${String(data.length).padStart(10, "0")} 00000 n \n`;
        data += `${i + 1} 0 obj\n${object}\nendobj\n`;
    }
    return data + xref + `trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${data.length}\n%%EOF`;
}

test("extracts PDF and converted Office text, reads CSV and TXT, and sorts by rank", async (t) => {
    const names = ["a.pdf", "b.DOCX", "c.csv", "d.txt", "e.xlsx"];
    const prompts: string[] = [];
    const requests = mockServices(t, names, {
        [`${drive}/0/content`]: new Response(pdf()),
        [`${drive}/1/content?format=pdf`]: new Response(pdf()),
        [`${drive}/2/content`]: new Response("café,2026"),
        [`${drive}/3/content`]: new Response("word ".repeat(10_000) + "last"),
        [completions]: async (req) => {
            const body = await req.json();
            assert.equal(body.model, "gpt-6-luna");
            prompts.push(body.messages[1].content);
            return Response.json({ choices: [{ message: { content: `part ${prompts.length}` } }] });
        },
    });
    const contents = ["part 1", "part 2", "part 3", "part 4\npart 5", "Unsupported File Type"];
    assert.deepEqual(await preprocess(request()), {
        status: 200,
        jsonBody: names.map((name, i) => ({
            name, webUrl: `https://example.org/a%20b/${i}`, rank: 5 - i, contents: contents[i],
        })).reverse(),
    });
    assert.equal((await requests[1].json()).requests[0].query.queryString, "report");
    for (const prompt of prompts) assert.ok(prompt.includes("Which quarter?"));
    assert.match(prompts[0], /Quarter three/);
    assert.match(prompts[1], /Quarter three/);
    assert.match(prompts[2], /café,2026/);
    assert.equal(prompts[3].match(/word/g)?.length, 10_000);
    assert.match(prompts[4], /last/);
});

for (const [name, handler] of Object.entries({ retrieveFiles, preprocess })) {
    test(`${name} handles missing auth, empty results and upstream failures`, async (t) => {
        const requests = mockServices(t, [], {});
        const unauthenticated = new HttpRequest({ method: "GET", url: "http://localhost/" });
        assert.deepEqual(await handler(unauthenticated), { status: 400, body: "Authorization header is missing" });
        assert.equal(requests.length, 0);
        assert.deepEqual(await handler(request()), { status: 200, body: "No results found" });

        mockServices(t, [], { [token]: new Response("private details", { status: 401 }) });
        assert.deepEqual(await handler(request()), {
            status: 500, body: "Failed to obtain OBO token: Request failed with status code 401",
        });

        const denied = () => Response.json({ error: { message: "denied" } }, { status: 403 });
        mockServices(t, [], { [`${graph}/search/query`]: denied() });
        const prefix = "Error performing search or processing results: ";
        assert.deepEqual(await handler(request()), { status: 500, body: prefix + "denied" });

        mockServices(t, ["private.txt"], { [`${drive}/0/content`]: denied() });
        assert.deepEqual(await handler(request()), {
            status: 500, body: prefix + "Failed to fetch content for private.txt: Graph request failed with status code 403",
        });
    });
}

test("keeps model failures in the affected file", async (t) => {
    mockServices(t, ["a.txt"], {
        [`${drive}/0/content`]: new Response("text"),
        [completions]: Response.json({ error: { message: "bad request" } }, { status: 400 }),
    });
    const response = await preprocess(request());
    assert.equal(response.status, 200);
    assert.match(response.jsonBody[0].contents, /^Error processing text with OpenAI.*bad request/);
});

test("all seven TypeScript excerpts match the source files", () => {
    const read = (file: string) => readFileSync(file, "utf8").replaceAll("\r\n", "\n");
    const guide = read("Using_Azure_Functions_and_Microsoft_Graph_to_Query_SharePoint.md");
    const sources = ["search.mts", "solution_one_file_retrieval.mts", "solution_two_preprocessing.mts"].map(read);
    const blocks = [...guide.matchAll(/^```typescript\n([\s\S]*?)\n```$/gm)];
    assert.equal(blocks.length, 7);
    for (const [, block] of blocks) {
        assert.ok(sources.some((source) => source.includes(block)), `Outdated excerpt: ${block.split("\n")[0]}`);
    }
});
