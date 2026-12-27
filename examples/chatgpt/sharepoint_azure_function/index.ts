import { app } from "@azure/functions";
import { retrieveFiles } from "./solution_one_file_retrieval.js";
import { preprocess } from "./solution_two_preprocessing.js";

// Require Microsoft Entra authentication on the app. Neither route needs a function key.
app.http("retrieveFiles", { authLevel: "anonymous", handler: retrieveFiles });
app.http("preprocess", { authLevel: "anonymous", handler: preprocess });
