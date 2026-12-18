from uuid import uuid4

import pytest

from agent import rag, state
from agent.agent import compare_size


def test_reindex(tmp_path,monkeypatch):
    class Embedding:
        def embed(self, texts):
            for _ in texts:
                yield self
        def tolist(self):
            return [1.] * 384

    monkeypatch.setattr(rag, "get_model", Embedding)
    path = tmp_path/"knowledge.jsonl"
    name = uuid4().hex
    ids = []
    try:
        for version in (1,2):
            docs = [dict(document_id=name+scope,version=version,title="Test",text="text",
                         scope=scope,tenant_id=tenant,status="current",source_kind="manual")
                    for scope,tenant in [("public",None),("tenant","a"),("operator","a")]]
            docs.append(dict(docs[0],status="obsolete",version=0))
            path.write_text("\n".join(rag.json.dumps(d) for d in docs),encoding="utf8")
            index = rag.index_documents(path)
            ids.append(index)
            assert rag.index_documents(path)==index
            for tenant,role,n in [("b","operator",1),("a","user",2),("a","operator",3)]:
                hits = rag.search_knowledge("q",dict(tenant_id=tenant,role=role),index_id=index)
                assert len(hits)==n
                assert all(hit["version"]==version for hit in hits)
        assert ids[0]!=ids[1]
        with state.db() as cur:
            assert cur.execute("SELECT count(*) AS n FROM rag.chunks WHERE index_id=ANY(%s)",(ids,)).fetchone()["n"]==8
    finally:
        with state.db() as cur:
            cur.execute("DELETE FROM rag.chunks WHERE index_id=ANY(%s)",(ids,))


@pytest.mark.parametrize("size,expected",[("1 ГиБ","укладывается"),("1025 МиБ","превышает")])
def test_compare(size,expected):
    facts = dict(search_knowledge=[dict(document_id="upload_limits",text="Team — 1024 МиБ")])
    compare_size(size+" на Team",facts)
    assert expected in list(facts.values())[-1]
