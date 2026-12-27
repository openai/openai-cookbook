import { extname } from "node:path";
import { type Client, ResponseType } from "@microsoft/microsoft-graph-client";
import OpenAI from "openai";
import { PDFParse } from "pdf-parse";
import { createSearchHandler } from "./search.mjs";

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
