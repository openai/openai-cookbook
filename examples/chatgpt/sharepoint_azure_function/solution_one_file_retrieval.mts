import { Buffer } from "node:buffer";
import { type Client, ResponseType } from "@microsoft/microsoft-graph-client";
import type { DriveItem } from "@microsoft/microsoft-graph-types";
import { createSearchHandler } from "./search.mjs";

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

export const retrieveFiles = createSearchHandler(
    (client, file) => getDriveItemContent(client, file.path),
    (results) => ({ openaiFileResponse: results }),
);
