"""
Cohere Embed v4 wrapper for Amazon Bedrock.

Drop-in replacement for LangChain's BedrockEmbeddings that handles
Cohere Embed v4's different API format:
  - Request: { "texts": [...], "input_type": "search_query"|"search_document", "embedding_types": ["float"] }
  - Response: { "embeddings": { "float": [[...]] } }

Uses the direct model ID (cohere.embed-v4:0) with a bedrock-runtime
client pointed at us-east-1 (where the model is available).
"""

import json
import logging
from langchain_core.embeddings import Embeddings

logger = logging.getLogger(__name__)

# Cohere Embed accepts at most 96 texts per request.
# https://docs.cohere.com/reference/embed
MAX_TEXTS_PER_REQUEST = 96


class CohereBedrockEmbeddings(Embeddings):
    """Thin wrapper around Bedrock's invoke_model for Cohere Embed v4.

    Extends LangChain's Embeddings base class so it can be used anywhere
    BedrockEmbeddings is expected (PGVector, etc.).
    """

    def __init__(self, *, model_id: str, client, region_name: str):
        self.model_id = model_id
        self.client = client
        self.region_name = region_name
        logger.info(f"CohereBedrockEmbeddings initialized with model_id={self.model_id}")

    def embed_query(self, text: str) -> list[float]:
        """Embed a single query string (for search/matching)."""
        return self._embed([text], input_type="search_query")[0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed a list of document strings (for indexing)."""
        return self._embed(texts, input_type="search_document")

    def _embed(self, texts: list[str], input_type: str) -> list[list[float]]:
        """Embed texts, splitting into requests of at most MAX_TEXTS_PER_REQUEST.

        Callers such as SemanticChunker (one call per page) and LangChain's
        index() (batches of 100) can pass more texts than Cohere accepts in
        one request. Results are returned in input order.
        """
        embeddings: list[list[float]] = []
        for start in range(0, len(texts), MAX_TEXTS_PER_REQUEST):
            embeddings.extend(
                self._embed_batch(texts[start:start + MAX_TEXTS_PER_REQUEST], input_type)
            )
        return embeddings

    def _embed_batch(self, texts: list[str], input_type: str) -> list[list[float]]:
        """Call Bedrock invoke_model with Cohere Embed v4 request format."""
        body = json.dumps({
            "texts": texts,
            "input_type": input_type,
            "embedding_types": ["float"],
        })

        response = self.client.invoke_model(
            modelId=self.model_id,
            body=body,
            accept="*/*",
            contentType="application/json",
        )

        result = json.loads(response["body"].read())
        embeddings = result.get("embeddings", {}).get("float", [])

        if not embeddings:
            logger.error(f"Cohere Embed v4 returned no embeddings. Response keys: {list(result.keys())}")
            raise ValueError("Cohere Embed v4 returned empty embeddings")

        if len(embeddings) != len(texts):
            raise ValueError(
                f"Cohere Embed v4 returned {len(embeddings)} embeddings for {len(texts)} texts"
            )

        return embeddings
