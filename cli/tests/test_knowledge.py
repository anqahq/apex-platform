from apex_cli.knowledge import plan_sync, sha256_of


def row(id: str, source: str, sha: str | None) -> dict:
    return {"id": id, "source": source, "metadata": {"sha256": sha} if sha else {}}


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
