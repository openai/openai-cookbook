import type { Context, HttpRequest } from '@azure/functions';
import { Client } from '@microsoft/microsoft-graph-client';
import { Buffer } from 'node:buffer';
import qs from 'node:querystring';
import axios from 'axios';

interface SearchResults {
    value: {
        hitsContainers: {
            total: number;
            hits: {
                rank: number;
                resource: {
                    '@odata.type': string;
                    name: string;
                    id: string;
                    webUrl: string;
                    parentReference: { driveId: string };
                };
            }[];
        }[];
    }[];
}

const errorMessage = (error: unknown) => error instanceof Error ? error.message : String(error);

const initGraphClient = (accessToken: string) => {
    return Client.init({
        authProvider: (done) => {
            done(null, accessToken); // Pass the access token for Graph API calls
        }
    });
};

//// --------- AUTHENTICATION AND TOKEN MANAGEMENT ---------
// Function to obtain OBO token. This will take the access token in request header (scoped to this Function App) and generate a new token to use for Graph API
const getOboToken = async (userAccessToken: string) => {
    const { TENANT_ID, CLIENT_ID, MICROSOFT_PROVIDER_AUTHENTICATION_SECRET } = process.env;
    const scope = 'https://graph.microsoft.com/.default';
    const oboTokenUrl = `https://login.microsoftonline.com/${TENANT_ID}/oauth2/v2.0/token`;

    const params = {
        client_id: CLIENT_ID,
        client_secret: MICROSOFT_PROVIDER_AUTHENTICATION_SECRET,
        grant_type: 'urn:ietf:params:oauth:grant-type:jwt-bearer',
        assertion: userAccessToken,
        requested_token_use: 'on_behalf_of',
        scope: scope
    };

    try {
        const response = await axios.post<{ access_token: string }>(oboTokenUrl, qs.stringify(params), {
            headers: {
                'Content-Type': 'application/x-www-form-urlencoded'
            }
        });
        return response.data.access_token; // OBO token
    } catch (error) {
        console.error('Error obtaining OBO token:', errorMessage(error));
        throw error;
    }
};

const getDriveItemContent = async (client: Client, driveId: string, itemId: string, name: string) => {
    try {
        const filePath = `/drives/${driveId}/items/${itemId}`;
        const fileStream = await client.api(filePath + '/content').getStream();
        const chunks: Uint8Array[] = [];
        for await (const chunk of fileStream) chunks.push(chunk);
        const file = await client.api(filePath).get();
        return { name: file.name, mime_type: file.file.mimeType, content: Buffer.concat(chunks).toString('base64') };
    } catch (error) {
        console.error('Error fetching drive content:', error);
        throw new Error(`Failed to fetch content for ${name}: ${errorMessage(error)}`);
    }
};

export default async function handler(context: Context, req: HttpRequest) {
    const searchTerm = req.query.searchTerm || (req.body && req.body.searchTerm);
    if (!req.headers.authorization) {
        context.res = {
            status: 400,
            body: 'Authorization header is missing'
        };
        return;
    }
    /// The below takes the token passed to the function, to use to get an OBO token.
    const bearerToken = req.headers.authorization.split(' ')[1];
    let accessToken;
    try {
        accessToken = await getOboToken(bearerToken);
    } catch (error) {
        context.res = {
            status: 500,
            body: `Failed to obtain OBO token: ${errorMessage(error)}`
        };
        return;
    }
    // Initialize the Graph Client using the initGraphClient function defined above
    const client = initGraphClient(accessToken);
    // this is the search body to be used in the Microsoft Graph Search API: https://learn.microsoft.com/en-us/graph/search-concept-files
    const requestBody = {
        requests: [
            {
                entityTypes: ['driveItem'],
                query: {
                    queryString: searchTerm
                },
                from: 0,
                // the below is set to summarize the top 10 search results from the Graph API, but can configure based on your documents.
                size: 10
            }
        ]
    };

    try {
        // This is where we are doing the search
        const list: SearchResults = await client.api('/search/query').post(requestBody);

        const processList = async () => {
            const results: Awaited<ReturnType<typeof getDriveItemContent>>[] = [];

            await Promise.all(list.value[0].hitsContainers.map(async (container) => {
                for (const hit of container.hits) {
                    if (hit.resource["@odata.type"] === "#microsoft.graph.driveItem") {
                        const { name, id } = hit.resource;
                        const driveId = hit.resource.parentReference.driveId;
                        const contents = await getDriveItemContent(client, driveId, id, name);
                        results.push(contents)
                    }
                }
            }));

            return results;
        };
        let results;
        if (list.value[0].hitsContainers[0].total == 0) {
            // Return no results found to the API if the Microsoft Graph API returns no results
            results = 'No results found';
        } else {
            // If the Microsoft Graph API does return results, then run processList to iterate through.
            results = await processList();
            results = {'openaiFileResponse': results}
        }
        context.res = {
            status: 200,
            body: results
        };
    } catch (error) {
        context.res = {
            status: 500,
            body: `Error performing search or processing results: ${errorMessage(error)}`,
        };
    }
}
