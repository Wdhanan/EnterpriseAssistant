"""Add indexes for hybrid chunk retrieval."""

from typing import Sequence, Union

from alembic import op

revision: str = "0005_add_hybrid_search_indexes"
down_revision: Union[str, None] = "0004_add_chunk_embeddings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX ix_document_chunks_embedding_hnsw "
        "ON document_chunks USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64) "
        "WHERE embedding IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX ix_document_chunks_text_search "
        "ON document_chunks USING gin "
        "(to_tsvector('simple'::regconfig, text))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX ix_document_chunks_text_search")
    op.execute("DROP INDEX ix_document_chunks_embedding_hnsw")
