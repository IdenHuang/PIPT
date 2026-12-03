"""
CohereBedrockEmbeddings splits requests into groups of at most 96 texts.

Cohere Embed accepts at most 96 texts per request
(https://docs.cohere.com/reference/embed). SemanticChunker embeds every
sentence on a page in one call and LangChain's index() embeds in batches of
100, so both could exceed the cap. Both copies of the wrapper (data_ingestion
and text_generation) are tested.
"""

import importlib.util
import io
import json
import os
import sys
import types

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_COPIES = {
    "data_ingestion": os.path.join(_ROOT, "cdk", "data_ingestion", "src", "helpers", "cohere_embeddings.py"),
    "text_generation": os.path.join(_ROOT, "cdk", "text_generation", "src", "helpers", "cohere_embeddings.py"),
}


def _load(name, monkeypatch):
    # The CI test stage does not install LangChain, so stub the one import the
    # wrapper needs (its Embeddings base class), as the other suites here do.
    core = types.ModuleType("langchain_core")
    core.__path__ = []
    embeddings = types.ModuleType("langchain_core.embeddings")
    embeddings.Embeddings = type("Embeddings", (), {})
    monkeypatch.setitem(sys.modules, "langchain_core", core)
    monkeypatch.setitem(sys.modules, "langchain_core.embeddings", embeddings)

    spec = importlib.util.spec_from_file_location(f"cohere_embeddings_{name}", _COPIES[name])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeBedrockClient:
    """Returns one embedding per text: [index of the text in its request, len(text)]."""

    def __init__(self, drop_one=False):
        self.requests = []
        self.drop_one = drop_one

    def invoke_model(self, *, modelId, body, accept, contentType):
        payload = json.loads(body)
        texts = payload["texts"]
        self.requests.append(payload)
        if len(texts) > 96:
            raise AssertionError(f"request with {len(texts)} texts exceeds Cohere's cap of 96")
        vectors = [[float(len(self.requests)), float(int(t))] for t in texts]
        if self.drop_one:
            vectors = vectors[:-1]
        return {"body": io.BytesIO(json.dumps({"embeddings": {"float": vectors}}).encode())}


@pytest.fixture(params=sorted(_COPIES))
def module(request, monkeypatch):
    return _load(request.param, monkeypatch)


def _embeddings(module, client):
    return module.CohereBedrockEmbeddings(model_id="cohere.embed-v4:0", client=client, region_name="us-east-1")


@pytest.mark.parametrize("count,expected_sizes", [
    (1, [1]),
    (96, [96]),
    (97, [96, 1]),
    (100, [96, 4]),
    (200, [96, 96, 8]),
])
def test_embed_documents_splits_into_requests_of_96(module, count, expected_sizes):
    client = FakeBedrockClient()
    texts = [str(i) for i in range(count)]

    result = _embeddings(module, client).embed_documents(texts)

    assert [len(r["texts"]) for r in client.requests] == expected_sizes
    # One embedding per input, in input order.
    assert [int(v[1]) for v in result] == list(range(count))
    assert all(r["input_type"] == "search_document" for r in client.requests)


def test_embed_query_sends_one_request(module):
    client = FakeBedrockClient()

    vector = _embeddings(module, client).embed_query("7")

    assert vector == [1.0, 7.0]
    assert len(client.requests) == 1
    assert client.requests[0]["input_type"] == "search_query"


def test_empty_input_makes_no_request(module):
    client = FakeBedrockClient()

    assert _embeddings(module, client).embed_documents([]) == []
    assert client.requests == []


def test_count_mismatch_raises(module):
    client = FakeBedrockClient(drop_one=True)

    with pytest.raises(ValueError, match="returned 95 embeddings for 96 texts"):
        _embeddings(module, client).embed_documents([str(i) for i in range(96)])


def test_text_generation_embed_symmetric_splits(monkeypatch):
    module = _load("text_generation", monkeypatch)
    client = FakeBedrockClient()

    result = _embeddings(module, client).embed_symmetric([str(i) for i in range(150)])

    assert [len(r["texts"]) for r in client.requests] == [96, 54]
    assert len(result) == 150
    assert all(r["input_type"] == "search_query" for r in client.requests)
