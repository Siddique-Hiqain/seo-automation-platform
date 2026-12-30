from functools import lru_cache
from fastembed import TextEmbedding
from app.core.config import settings


# fastembed's default of 256 texts per batch can use several GB of RAM on
# full-size chunks, and the process keeps that memory afterwards.
EMBED_BATCH_SIZE = 8


@lru_cache
def get_embedding_model() -> TextEmbedding:
    return TextEmbedding(
        model_name=settings.embedding_model,
    )


def embed_passages(
    texts: list[str],
) -> list[list[float]]:

    model = get_embedding_model()

    embeddings = model.passage_embed(
        texts,
        batch_size=EMBED_BATCH_SIZE,
    )

    return [
        vector.tolist()
        for vector in embeddings
    ]


def embed_query(
    text: str,
) -> list[float]:

    model = get_embedding_model()

    vector = next(
        model.query_embed(
            [text]
        )
    )

    return vector.tolist()