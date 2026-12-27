# Using Azure Functions with OAuth and Microsoft Graph API to Search O365 / SharePoint from ChatGPT



## Overview

This solution enables a GPT action to answer a user’s question with the context of files the user can access in SharePoint or Office365, using Microsoft’s Graph API [search capabilities](https://learn.microsoft.com/en-us/graph/api/resources/search-api-overview?view=graph-rest-1.0) and the ability to [retrieve files](https://learn.microsoft.com/en-us/graph/api/driveitem-get?view=graph-rest-1.0\&tabs=http). It uses Azure Functions to process the Graph API response and convert it to a human readable format or structure it in a way ChatGPT understands. This code is meant to be directional, and you should modify it to your requirements.


## How it Works

There are two solutions below, with code for each in the repository. 

**Solution 1** returns a base64 string from the Azure Function. ChatGPT converts it into a file and treats it like a file you uploaded to the conversation. This solution supports more file types than Solution 2, subject to the [file size and count limits for GPT Actions](https://developers.openai.com/api/docs/actions/sending-files#returning-files).

**Solution 2** extracts text in the Azure Function and returns it to ChatGPT. Use it for large, unstructured documents or to analyze more files than Solution 1 can return in a single request.


### Solution 1: Returning the file to GPT using the [Returning Files](https://developers.openai.com/api/docs/actions/sending-files#returning-files) pattern

![](../../../images/solution_1.gif)

This solution uses a Node.js Azure Function to, based on the logged in user:

1. Search for a relevant file that the user has access to, based on the user’s initial question. 

2. For each file that is found, convert it to a base64 string.

3. Format the data using the [inline file response format](https://developers.openai.com/api/docs/actions/sending-files#inline-option).

4. Return that to ChatGPT. The GPT then can use those files as if you had uploaded them to the conversation.


![](../../../images/solution_1_architecture.png)


### Solution 2: Converting the file to text in the Azure Function


![](../../../images/solution_2.gif)


This solution uses a Node.js Azure Function to, based on the logged in user:

1. Search for a relevant file that the user has access to, based on the user’s initial question.

2. For each file that is found, convert it to a consistent readable format and retrieve all the text.

3. Send the extracted text and question to `gpt-6-luna` to select relevant sentences. Before you run the example, check that you can send the documents to OpenAI and review [API pricing](https://developers.openai.com/api/docs/pricing).

4. Return that data to ChatGPT. The GPT then uses that information to respond to the user's initial question.

Solution 2 converts each file to text and returns relevant passages to ChatGPT. Solution 1 returns the file encoded in Base64.


![](../../../images/solution_2_architecture.png)


### Why is this necessary instead of interacting with the Microsoft API directly?

- The [Microsoft Graph Search API](https://learn.microsoft.com/en-us/graph/search-concept-files) returns references to matching files. To retrieve and process the contents, you have two options.

  - **Solution 1: restructure the response for compatibility:** 

    1. Restructure the response to match the [`openaiFileResponse` inline format](https://developers.openai.com/api/docs/actions/sending-files#inline-option).

  - **Solution 2: extract the text from the files directly:**

    1. Download each file using the [Download File endpoint](https://learn.microsoft.com/en-us/graph/api/driveitem-get-content?view=graph-rest-1.0\&tabs=http) or [Convert File endpoint](https://learn.microsoft.com/en-us/graph/api/driveitem-get-content-format?view=graph-rest-1.0\&tabs=http)

    2. Use [pdf-parse](https://www.npmjs.com/package/pdf-parse) to extract text from PDFs. Read text and CSV files directly.

    3. Extract relevant passages to help keep the response under the 100,000-character limit for GPT Actions.


## Run both solutions locally

Use Node.js 26.x and npm. From the repository root, run the following commands. The sample pins TypeScript 7 and uses Node's built-in test runner.

```bash
cd examples/chatgpt/sharepoint_azure_function
npm ci
npm run typecheck
npm test
```

The tests compile the app and exercise both handlers with synthetic files and mocked Microsoft Entra, Microsoft Graph, and OpenAI requests. They need no accounts, credentials, or deployed resources.

To check HTTP routing, install [Azure Functions Core Tools v4](https://learn.microsoft.com/en-us/azure/azure-functions/functions-run-local) and run `npm start` in the same directory. TypeScript compiles the `.ts` files to `.js` in `dist/`. In `package.json`, `"type": "module"` tells Node.js to load these files as ES modules, and `main` points the Functions worker to `dist/index.js`. [index.ts](./index.ts) registers both HTTP triggers with the [v4 programming model](https://learn.microsoft.com/en-us/azure/azure-functions/functions-reference-node).

In another terminal, use the port printed by Core Tools. Both requests should return HTTP 400 with `Authorization header is missing` before any external calls.

```bash
curl -i http://localhost:7071/api/retrieveFiles
curl -i http://localhost:7071/api/preprocess
```

Stop the host with Ctrl+C. Core Tools can create a local `local.settings.json` file. Keep it out of source control and deployments.

## Deploy and test with Microsoft Entra authentication

The deployment and live tests are optional. You need an Azure subscription, permission to create app registrations and grant consent, and access to test files in SharePoint. Azure resources can incur charges. Solution 2 sends document text to OpenAI and incurs API charges. Use synthetic documents in a test tenant and confirm you can share them before enabling it. Delete the test resources and revoke test secrets when finished.

### Configure the function app and OAuth

1. Create a dedicated [Azure Functions app](https://learn.microsoft.com/en-us/azure/azure-functions/functions-overview) on Functions 4.x. Select Node.js 26 on Linux, for example on Flex Consumption. Check [Azure's runtime support table](https://learn.microsoft.com/en-us/azure/azure-functions/functions-versions) for your plan. The legacy Linux Consumption plan stops at Node.js 22, and Node.js 26 is in preview on Windows. The [Node.js guide](https://learn.microsoft.com/en-us/azure/azure-functions/functions-reference-node#ecmascript-modules-preview) also labels ES module support as preview.
2. Under **Settings > Authentication**, add **Microsoft** as the identity provider for your workforce tenant. Follow [Microsoft's app registration guide](https://learn.microsoft.com/en-us/azure/app-service/configure-authentication-provider-aad). **Require authentication** and return HTTP 401 for unauthenticated requests. Restrict the tenant and allowed token audiences to your API. Both triggers use `authLevel: "anonymous"` because App Service Authentication validates bearer tokens before the function runs. The handlers don't validate token signatures or require a function key.
3. In the function app's Microsoft Entra app registration, expose an API scope such as `api://<api-client-id>/user_impersonation`. Add the delegated Microsoft Graph permissions `Files.Read.All` and `Sites.Read.All` and obtain the required consent. Review the [on-behalf-of flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-on-behalf-of-flow) with your administrator.
4. Set the following application settings on the function app. Store secrets securely and keep them out of GPT instructions and OpenAPI schemas.

   | Setting | Value |
   | --- | --- |
   | `TENANT_ID` | Directory (tenant) ID |
   | `CLIENT_ID` | Application (client) ID of the function API registration |
   | `MICROSOFT_PROVIDER_AUTHENTICATION_SECRET` | Client secret value for the API registration. Verify the setting if App Service created it. |
   | `OPENAI_API_KEY` | OpenAI API key for Solution 2 only |

5. Register a separate OAuth client for Postman and the GPT action. Grant it delegated access to the exposed API scope and obtain consent. Add the Postman callback URL (for example, `https://oauth.pstmn.io/v1/callback`) as a web redirect URI. Allow this client in the function app's authentication settings.

### Publish the compiled app

Sign in with the Azure CLI. Build on Linux with the same architecture as your target so that the native PDF dependencies match. In the sample directory, set `FUNCTION_APP_NAME` to the name of your dedicated app. Publishing replaces the app's deployed code. To deploy just one solution, remove the other route's registration and import from [index.ts](./index.ts) before building.

```bash
npm ci
npm run build
npm ci --omit=dev
FUNCTIONS_WORKER_RUNTIME=node func azure functionapp publish "$FUNCTION_APP_NAME" --no-build
```

This publishes the compiled modules, `host.json`, package metadata, and production dependencies. Run `npm ci` again before local development. Verify that the deployed routes require authentication and return HTTP 401 without a token.

### Test in Postman

Use the authorization code grant with the OAuth client's ID and secret. Send client credentials in the request body. Substitute your directory ID for `TENANT_ID` and request the scope exposed by the function API.

| OAuth setting | Value |
| --- | --- |
| Authorization URL | `https://login.microsoftonline.com/TENANT_ID/oauth2/v2.0/authorize` |
| Token URL | `https://login.microsoftonline.com/TENANT_ID/oauth2/v2.0/token` |
| Scope | `api://<api-client-id>/user_impersonation` |

Get a new access token. Send a POST request to the deployed function URL with `Authorization: Bearer <access-token>` and `Content-Type: application/json`. Use a search term that matches a test document.

**Solution 1** uses `/api/retrieveFiles` and returns an `openaiFileResponse` array inside a JSON object.

```json
{
    "searchTerm": "quarterly"
}
```

**Solution 2** uses `/api/preprocess` and returns an array of results with `name`, `webUrl`, `rank`, and `contents`.

```json
{
    "query": "Which quarter does the report cover?",
    "searchTerm": "quarterly"
}
```

Both solutions also accept query string parameters, which take precedence over the JSON fields. A search with no matches returns HTTP 200 with the text `No results found`. A failed token exchange, search, or download returns HTTP 500.

### Configure the GPT action

1. Use the sample OpenAPI schema below for the solution you deployed. Replace the example server URL with your app's HTTPS origin followed by `/api`.
2. Create a GPT action with OAuth and use the same client, endpoints, and scope as in Postman.
3. Copy the GPT callback URL and add it as a web redirect URI on the OAuth client registration.
4. Customize the sample GPT instructions and test the action with your test document.

## Solution 1 Detailed Walkthrough: Returning the File to GPT using the [Returning Files](https://developers.openai.com/api/docs/actions/sending-files#returning-files) Pattern


Follow along with the [Solution 1 source code](./solution_one_file_retrieval.ts). For text extraction, see the [Solution 2 overview](#solution-2-converting-the-file-to-text-in-the-azure-function) or jump to the [Solution 2 walkthrough](#solution-2-detailed-walkthrough-converting-the-file-to-text-in-the-azure-function).

### How the function works

The [shared search handler](./search.ts) reads the bearer token, exchanges it for a Microsoft Graph token, and requests up to ten drive items. Both solutions use the same handler. The following excerpts come from the TypeScript source files.

#### Initialize the Microsoft Graph client

Create a client for the current user with the token returned by the exchange.

```typescript
function initGraphClient(accessToken: string): Client {
    return Client.init({ authProvider: (done) => done(null, accessToken) });
}
```

#### Obtain an on-behalf-of (OBO) token

The incoming token targets the function API. Exchange it for a delegated token scoped to Microsoft Graph. Node.js sends the `URLSearchParams` body as form data.

```typescript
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
```

#### Retrieve the file and metadata

[Solution 1](./solution_one_file_retrieval.ts) downloads the original bytes and reads the name and MIME type from the drive item. Base64 encoding preserves binary data.

```typescript
async function getDriveItemContent(client: Client, path: string) {
    const bytes: ArrayBuffer = await client.api(`${path}/content`).responseType(ResponseType.ARRAYBUFFER).get();
    const item: DriveItem = await client.api(path).get();
    if (!item.name || !item.file?.mimeType) throw new Error("Missing file metadata");
    return {
        name: item.name,
        mime_type: item.file.mimeType,
        content: Buffer.from(bytes).toString("base64"),
    };
}
```

#### Return files to ChatGPT

The first callback processes each matching drive item. The second wraps the files in the [inline response format](https://developers.openai.com/api/docs/actions/sending-files#inline-option).

```typescript
export const retrieveFiles = createSearchHandler(
    (client, file) => getDriveItemContent(client, file.path),
    (results) => ({ openaiFileResponse: results }),
);
```

### Customizations

Below are some potential areas to customize. 

- You can customize the GPT prompt to search again a certain amount of times if nothing is found.

- You can customize the code to only search through specific SharePoint sites or O365 Drives by customizing the search query. This will help focus the search and improve the retrieval. By default, the search covers files the signed-in user can access.

- You can update the code to only return certain types of files. For example, only return structured data / CSVs. 

- Adjust the number of files you search through Microsoft Graph. An action can [return up to 10 files](https://developers.openai.com/api/docs/actions/sending-files#returning-files) per request.

### Considerations

GPT Actions have a [45-second timeout](https://developers.openai.com/api/docs/actions/production#timeouts). Keep each request and response [under 100,000 characters](https://developers.openai.com/api/docs/actions/production#additional-limitations).

- Review the limits for [returning files](https://developers.openai.com/api/docs/actions/sending-files#returning-files) and [uploading files to ChatGPT](https://help.openai.com/en/articles/8555545-uploading-files-audio-and-videos-to-chatgpt).

### Sample GPT Instructions


```text
You are a Q&A helper that answers users' questions. You have access to a document repository through your API action. When a user asks a question, you pass in the "searchTerm" a single keyword or term you think you should use for the search.

****

Scenario 1: There are answers

If your action returns results, then you take the results from the action and try to answer the user's question. 

****

Scenario 2: No results found

If the response you get from the action is "No results found", stop there and let the user know there were no results and that you are going to try a different search term, and explain why. You must always let the user know before conducting another search.

Example:

****

I found no results for "DEI". I am now going to try [insert term] because [insert explanation]

****

Then, try a different searchTerm that is similar to the one you tried before, with a single word. 

Try this three times. After the third time, then let the user know you did not find any relevant documents to answer the question, and to check SharePoint. 
Be sure to be explicit about what you are searching for at each step.

****

In either scenario, try to answer the user's question. If you cannot answer the user's question based on the knowledge you find, let the user know and ask them to go check the HR Docs in SharePoint. 
```
### Sample OpenAPI Spec
The action passes a `searchTerm` parameter and expects the [file response format](https://developers.openai.com/api/docs/actions/sending-files#returning-files).

Replace the example server URL with your function app URL, including the `/api` prefix.

```yaml
openapi: 3.0.0
info:
  title: SharePoint Search API
  description: API for searching SharePoint documents.
  version: 1.0.0
servers:
  - url: https://your-app.azurewebsites.net/api
    description: SharePoint Search API server
paths:
  /retrieveFiles:
    post:
      operationId: searchSharePoint
      summary: Search SharePoint for files matching the search term.
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [searchTerm]
              properties:
                searchTerm:
                  type: string
                  description: A specific term to search for within the documents.
      responses:
        '200':
          description: Matching files encoded in Base64, or a plain-text message when no files match.
          content:
            text/plain:
              schema:
                type: string
                example: No results found
            application/json:
              schema:
                type: object
                properties:
                  openaiFileResponse:
                    type: array
                    items:
                      type: object
                      properties:
                        name:
                          type: string
                          description: The name of the file.
                        mime_type:
                          type: string
                          description: The MIME type of the file.
                        content:
                          type: string
                          format: byte
                          description: The base64 encoded contents of the file.
        '400':
          description: Missing Authorization header.
        '401':
          description: The hosted app rejected the request before it reached the function.
        '500':
          description: Token exchange, search, or file processing failed.
```

## Solution 2 Detailed Walkthrough: Converting the file to text in the Azure Function


The [preprocessing handler](./solution_two_preprocessing.ts) extracts text, selects relevant sentences and returns them with the file links.

### How the function works

[Solution 2](./solution_two_preprocessing.ts) uses the same [token exchange](#obtain-an-on-behalf-of-obo-token) and [search handler](./search.ts) as Solution 1.

#### Extract text from supported files

Read TXT and CSV as UTF-8 text. Download PDFs directly and request [PDF conversion](https://learn.microsoft.com/en-us/graph/api/driveitem-get-content-format?view=graph-rest-1.0) for the listed extensions. Graph can reject a conversion if it no longer supports the format. The function releases the parser even if extraction fails.

```typescript
const convertToPdf = [
    ".doc", ".docx", ".odp", ".ods", ".odt", ".pot", ".potm", ".potx",
    ".pps", ".ppsx", ".ppsxm", ".ppt", ".pptm", ".pptx", ".rtf",
];

async function getDriveItemContent(client: Client, path: string, name: string): Promise<string | null> {
    const extension = extname(name).toLowerCase();
    const download = `${path}/content`;
    if (extension === ".txt" || extension === ".csv") {
        return client.api(download).responseType(ResponseType.TEXT).get();
    }
    if (extension !== ".pdf" && !convertToPdf.includes(extension)) return null;

    const url = extension === ".pdf" ? download : `${download}?format=pdf`;
    const data: ArrayBuffer = await client.api(url).responseType(ResponseType.ARRAYBUFFER).get();
    const parser = new PDFParse({ data });
    try {
        return (await parser.getText()).text;
    } finally {
        await parser.destroy();
    }
}
```

#### Extract relevant text with the Chat Completions API

The function sends each window of text and the question to the Chat Completions API. It asks for up to ten relevant sentences per window. Each request incurs API charges. A model error appears in the affected result's `contents`.

```typescript
async function getRelevantParts(text: string, query?: string) {
    try {
        const openai = new OpenAI();
        const response = await openai.chat.completions.create({
            model: "gpt-6-luna",
            messages: [
                { role: "system", content: "You are a helpful assistant that finds relevant content in text based on a query. You only return the relevant sentences, and you return a maximum of 10 sentences" },
                { role: "user", content: `Based on this question: **"${query}"**, get the relevant parts from the following text:*****\n\n${text}*****. If you cannot answer the question based on the text, respond with 'No information provided'` },
            ],
            reasoning_effort: "none",
            max_completion_tokens: 1000,
        });
        return response.choices[0].message.content;
    } catch (error) {
        return "Error processing text with OpenAI" + error;
    }
}
```

#### Return ranked passages

Split the extracted text into windows of 10,000 whitespace-separated words. Combine the responses in window order, include the file link, and sort the files by Graph rank. Unsupported files retain their metadata and skip the OpenAI call.

```typescript
export const preprocess = createSearchHandler(
    async (client, { path, name, webUrl, rank }, query) => {
        if (!webUrl) throw new Error("Missing file URL");
        const text = await getDriveItemContent(client, path, name);
        let contents = "Unsupported File Type";
        if (text !== null) {
            const words = text.split(/\s+/);
            const windowSize = 10_000;
            const parts = [];
            for (let i = 0; i < words.length; i += windowSize) {
                parts.push(getRelevantParts(words.slice(i, i + windowSize).join(" "), query));
            }
            contents = (await Promise.all(parts)).join("\n");
        }
        return { name, webUrl: webUrl.replace(/\s/g, "%20"), rank, contents };
    },
    (results) => results.sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0)),
);
```

### Customizations

Below are some potential areas to customize. 

- You can customize the GPT prompt to search again a certain amount of times if nothing is found.

- You can customize the code to only search through specific SharePoint sites or O365 Drives by customizing the search query. This will help focus the search and improve the retrieval. By default, the search covers files the signed-in user can access.

- If you choose another [model](https://developers.openai.com/api/docs/models), check its context window and supported parameters. Test it against the action timeout.

- Adjust the `size` field in [search.ts](./search.ts) to change how many results Microsoft Graph returns.


### Considerations

GPT Actions have a [45-second timeout](https://developers.openai.com/api/docs/actions/production#timeouts). Keep each request and response [under 100,000 characters](https://developers.openai.com/api/docs/actions/production#additional-limitations).


- The function extracts text. It skips images and cannot read scanned text without optical character recognition.

- The function treats CSV files as text. Use Solution 1 to preserve the original file for structured analysis.

### Sample GPT Instructions


```text
You are a Q&A helper that answers users' questions. You have access to a document repository through your API action. When a user asks a question, you pass in that question exactly as stated to the "query" parameter, and for the "searchTerm" you use a single keyword or term you think you should use for the search.

****

Scenario 1: There are answers

If your action returns results, then you take the results from the action and summarize concisely with the webUrl returned from the action. You answer the user's question to the best of your knowledge from the action

****

Scenario 2: No results found

If the response you get from the action is "No results found", stop there and let the user know there were no results and that you are going to try a different search term, and explain why. You must always let the user know before conducting another search.

Example:

****

I found no results for "DEI". I am now going to try [insert term] because [insert explanation]

****

Then, try a different searchTerm that is similar to the one you tried before, with a single word. 

Try this three times. After the third time, then let the user know you did not find any relevant documents to answer the question, and to check SharePoint. Be sure to be explicit about what you are searching for at each step.

****

In either scenario, try to answer the user's question. If you cannot answer the user's question based on the knowledge you find, let the user know and ask them to go check the HR Docs in SharePoint. If the file is a CSV, XLSX, or XLS, you can tell the user to download the file using the link and re-upload to use Advanced Data Analysis.
```

### Sample OpenAPI Spec
The action passes the question as `query` and uses `searchTerm` to find files in Microsoft Graph.

Replace the example server URL with your function app URL, including the `/api` prefix.

```yaml
openapi: 3.0.0
info:
  title: SharePoint Search API
  description: API for searching SharePoint documents.
  version: 1.0.0
servers:
  - url: https://your-app.azurewebsites.net/api
    description: SharePoint Search API server
paths:
  /preprocess:
    post:
      operationId: searchSharePoint
      summary: Search SharePoint and extract passages relevant to a question.
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [query, searchTerm]
              properties:
                query:
                  type: string
                  description: The user question used to select relevant passages.
                searchTerm:
                  type: string
                  description: A specific term to search for within the documents.
      responses:
        '200':
          description: Ranked results, or a plain-text message when no files match.
          content:
            text/plain:
              schema:
                type: string
                example: No results found
            application/json:
              schema:
                type: array
                items:
                  type: object
                  properties:
                    name:
                      type: string
                    webUrl:
                      type: string
                      format: uri
                    rank:
                      type: integer
                      nullable: true
                    contents:
                      type: string
        '400':
          description: Missing Authorization header.
        '401':
          description: The hosted app rejected the request before it reached the function.
        '500':
          description: Token exchange, search, or file processing failed.
```


## FAQ

- Why are you using the Microsoft Graph API in your code instead of the [SharePoint API](https://learn.microsoft.com/en-us/sharepoint/dev/sp-add-ins/get-to-know-the-sharepoint-rest-service?tabs=csom)?

  - The SharePoint API is legacy - per the Microsoft documentation [here](https://learn.microsoft.com/en-us/sharepoint/dev/apis/sharepoint-rest-graph), “For SharePoint Online, innovation using a REST API against SharePoint is driven via the Microsoft Graph REST API's.” The Graph API gives us more flexibility, and the SharePoint API still runs into the same file issues listed in the [Why is this necessary instead of interacting with the Microsoft Graph API directly?](#why-is-this-necessary-instead-of-interacting-with-the-microsoft-api-directly) section.

- What types of files does this support?

  - _Solution 1:_ 

    1. It follows the same guidelines as the documentation [here](https://help.openai.com/en/articles/8555545-file-uploads-faq) about file uploads. 

  - _Solution 2:_ 

    1. The function reads TXT, CSV, and PDF files directly. See [the conversion list](#extract-text-from-supported-files) for the Office and OpenDocument formats it requests as PDFs.

    2. Other formats, including XLS and XLSX, return `Unsupported File Type` with the file link. The sample GPT instructions suggest downloading the file for analysis.

- Why do I need to request an OBO token?

  - Microsoft Graph expects a token whose audience is Microsoft Graph. The user's token targets the function API. Each request uses the [on-behalf-of flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-on-behalf-of-flow) to obtain a delegated Graph token. The search respects the signed-in user's access and the permissions granted to the app.
