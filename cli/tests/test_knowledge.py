from apex_cli.knowledge import plan_sync, sha256_of


def row(id: str, source: str, sha: str | None, managed: bool = True) -> dict:
    meta = {"sha256": sha} if sha else {}
    return {"id": id, "source": source, "metadata": {**meta, "managed_by": "apex-cli"} if managed else meta}


def test_new_file_is_uploaded():
    plan = plan_sync({"a.md": sha256_of("a")}, [])
    assert (plan.upload, plan.delete_ids, plan.unchanged) == (["a.md"], [], [])


def test_same_hash_is_unchanged_across_chunks():
    h = sha256_of("a")
    plan = plan_sync({"a.md": h}, [row("1", "a.md", h), row("2", "a.md", h)])
    assert (plan.upload, plan.delete_ids, plan.unchanged) == ([], [], ["a.md"])


def test_changed_file_deletes_all_old_chunks_then_uploads():
    plan = plan_sync({"a.md": sha256_of("new")}, [row("1", "a.md", "old"), row("2", "a.md", "old")])
    assert (plan.upload, plan.delete_ids) == (["a.md"], ["1", "2"])


def test_row_without_hash_counts_as_changed():
    assert plan_sync({"a.md": "h"}, [row("1", "a.md", None)]).upload == ["a.md"]


def test_remote_only_file_is_left_alone():
    plan = plan_sync({}, [row("1", "gone.md", "h")])
    assert (plan.upload, plan.delete_ids) == ([], [])


def test_documents_not_uploaded_by_the_cli_are_never_deleted_or_counted():
    h = sha256_of("a")
    plan = plan_sync({"a.md": h}, [row("1", "a.md", h, managed=False)])
    assert (plan.upload, plan.delete_ids) == (["a.md"], [])


def test_sync_pages_through_the_document_list_and_marks_uploads():
    import httpx

    from apex_cli.client import ApexClient
    from apex_cli.knowledge import PAGE_SIZE, sync_kb

    h = sha256_of("a")
    uploads: list[dict] = []
    seen: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/knowledge-bases"):
            return httpx.Response(200, json=[{"id": "kb", "name": "k"}])
        if request.method == "GET":
            params = dict(request.url.params)
            seen.append(params)
            start = int(params["skip"])
            rows = [row(str(i), f"f{i}.md", "x") for i in range(start, min(start + PAGE_SIZE, PAGE_SIZE + 3))]
            rows += [row("m", "a.md", h)] if start else []
            return httpx.Response(200, json=rows)
        uploads.append(__import__("json").loads(request.content))
        return httpx.Response(200, json={})

    client = ApexClient("https://x", "k", httpx.MockTransport(handler))
    plan = sync_kb(client, "k", {"a.md": h, "b.md": sha256_of("b")})
    assert [s["skip"] for s in seen] == ["0", str(PAGE_SIZE)]
    assert plan.unchanged == ["a.md"] and plan.upload == ["b.md"]
    assert uploads[0]["documents"][0]["metadata"]["managed_by"] == "apex-cli"
