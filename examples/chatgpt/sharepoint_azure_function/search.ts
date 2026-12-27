import type { HttpRequest, HttpResponseInit } from "@azure/functions";
import { Client, GraphError } from "@microsoft/microsoft-graph-client";
import type { DriveItem, SearchHit, SearchRequest, SearchResponse } from "@microsoft/microsoft-graph-types";

function initGraphClient(accessToken: string): Client {
    return Client.init({ authProvider: (done) => done(null, accessToken) });
}

async function getOboToken(userAccessToken: string): Promise<string> {
    const { TENANT_ID, CLIENT_ID, MICROSOFT_PROVIDER_AUTHENTICATION_SECRET } = process.env;
    if (!TENANT_ID || !CLIENT_ID || !MICROSOFT_PROVIDER_AUTHENTICATION_SECRET) {
        throw new Error("Missing Microsoft Entra configuration");
    }
    const response = await fetch(`https://login.microsoftonline.com/${TENANT_ID}/oauth2/v2.0/token`, {
        method: "POST",
        body: new URLSearchParams({
            client_id: CLIENT_ID,
            client_secret: MICROSOFT_PROVIDER_AUTHENTICATION_SECRET,
            grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer",
            assertion: userAccessToken,
            requested_token_use: "on_behalf_of",
            scope: "https://graph.microsoft.com/.default",
        }),
    });
    if (!response.ok) throw new Error(`Request failed with status code ${response.status}`);
    const token = await response.json() as { access_token?: string };
    if (!token.access_token) throw new Error("Missing access token");
    return token.access_token;
}

interface FileHit {
    path: string;
    name: string;
    webUrl: DriveItem["webUrl"];
    rank: SearchHit["rank"];
}

function message(error: unknown): string {
    if (error instanceof GraphError && !error.message) return `Graph request failed with status code ${error.statusCode}`;
    return error instanceof Error ? error.message : String(error);
}

export function createSearchHandler<T>(
    processFile: (client: Client, file: FileHit, query?: string) => Promise<T>,
    formatResults: (results: T[]) => unknown,
) {
    return async (request: HttpRequest): Promise<HttpResponseInit> => {
        const authorization = request.headers.get("authorization");
        if (!authorization) return { status: 400, body: "Authorization header is missing" };

        let accessToken: string;
        try {
            accessToken = await getOboToken(authorization.split(" ")[1]);
        } catch (error) {
            return { status: 500, body: `Failed to obtain OBO token: ${message(error)}` };
        }

        try {
            const client = initGraphClient(accessToken);
            const body = request.body ? await request.json() as { searchTerm?: string; query?: string } : null;
            const query = request.query.get("query") || body?.query;
            const search: SearchRequest = {
                entityTypes: ["driveItem"],
                query: { queryString: request.query.get("searchTerm") || body?.searchTerm },
                from: 0,
                size: 10,
            };
            const list: { value: SearchResponse[] } = await client.api("/search/query").post({ requests: [search] });
            const containers = list.value[0].hitsContainers;
            if (!containers?.length) throw new Error("Missing search results");
            if (containers[0].total === 0) return { status: 200, body: "No results found" };

            const results: T[] = [];
            await Promise.all(containers.map(async (container) => {
                for (const hit of container.hits ?? []) {
                    const item = hit.resource as (DriveItem & { "@odata.type"?: string }) | undefined;
                    if (item?.["@odata.type"] !== "#microsoft.graph.driveItem") continue;
                    const { id, name, parentReference, webUrl } = item;
                    if (!id || !name || !parentReference?.driveId) throw new Error("Incomplete drive item");
                    const path = `/drives/${parentReference.driveId}/items/${id}`;
                    try {
                        results.push(await processFile(client, { path, name, webUrl, rank: hit.rank }, query));
                    } catch (error) {
                        throw new Error(`Failed to fetch content for ${name}: ${message(error)}`);
                    }
                }
            }));
            return { status: 200, jsonBody: formatResults(results) };
        } catch (error) {
            return { status: 500, body: `Error performing search or processing results: ${message(error)}` };
        }
    };
}
