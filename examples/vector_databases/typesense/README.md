# Typesense

[Typesense](https://typesense.org/) is an open source search engine that you can [self-host](https://typesense.org/docs/guide/install-typesense.html) or run on [Typesense Cloud](https://cloud.typesense.org/). It stores vectors next to your documents, so you can combine keyword search, vector search, and filters in one query.

## Why Typesense?

Typesense keeps its index in memory, with a copy on disk, to return results quickly. It also sets sensible defaults, so you can get good results without tuning many options.

For OpenAI embeddings, Typesense supports:

- **Vectors you create:** Store embeddings from the OpenAI Embeddings API in a vector field and search them with an embedded query.
- **Automatic embeddings:** Configure a field to call the OpenAI Embeddings API for you, so Typesense embeds documents when you index them and queries when you search.
- **Hybrid search:** Combine keyword and semantic matches in one ranked list, and adjust how much each one counts.
- **Filtering:** Narrow vector and hybrid searches by attributes such as dates, numbers, and categories.

### Other features

Typesense also offers these features:

- Typo tolerance: Handles typographical errors out of the box.
- Tunable ranking: Adjust how results are ranked for your use case.
- Sorting: Sort results on a field at query time, for example by price.
- Faceting and filtering: Let users drill down and refine results.
- Grouping and distinct: Group similar results together to show more variety.
- Federated search: Search across multiple collections in a single HTTP request.
- Scoped API keys: Generate API keys that only allow access to certain records, for multi-tenant applications.
- Synonyms: Define words as equivalents of each other, so a search for one word also returns results for its synonyms.
- Curation and merchandising: Pin particular records to fixed positions in the search results.
- Raft-based clustering: Set up a distributed cluster that is highly available.
- No runtime dependencies: Typesense is a single binary that you can run locally or in production with one command.

## How to

- To build semantic and hybrid search with OpenAI embeddings, follow the notebook [Semantic and hybrid search with OpenAI embeddings and Typesense](./Using_Typesense_for_embeddings_search.ipynb). To run Typesense locally for the notebook, start it with the [`docker-compose.yml`](./docker-compose.yml) file in this folder.
- To learn more about vector search in Typesense, read the [vector search documentation](https://typesense.org/docs/30.2/api/vector-search.html).
