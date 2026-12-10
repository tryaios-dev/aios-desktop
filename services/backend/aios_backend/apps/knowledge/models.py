"""Tables My secure knowledge uses. Documents and their passages live in db/models.py
(KnowledgeDoc, KnowledgePassage), because chat reads them too.

The keyword index over the passages is an FTS5 table made by hand in migration 0024; Alembic does
not manage FTS tables, so ``db/migrations/env.py`` skips it (``FTS_TABLE``).
"""

FTS_TABLE = "knowledge_search"
