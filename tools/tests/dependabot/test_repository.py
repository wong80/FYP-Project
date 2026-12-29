from pathlib import Path

import pytest

from tools.dependabot.commands import CommandError, run
from tools.dependabot.plan import FixError
from tools.dependabot.repository import Repository
from tools.tests.dependabot.sandbox import Sandbox

LATIN = "requests==1.0  # für später\r\n".encode("latin-1")


def fix(repository: Repository, base: str, path: str, text: str, branch: str = "fix") -> None:
    with repository.workspace(base) as workspace:
        workspace.write({path: text})
        repository.push(workspace.commit([path], "Bump requests"), branch)


def test_the_default_branch_and_the_fix_branches_come_from_the_remote(
    git_defaults: None, tmp_path: Path
) -> None:
    sandbox = Sandbox(tmp_path, "trunk")
    commit = sandbox.publish({"a.txt": "1"})
    fixed = sandbox.publish({"a.txt": "2"}, "dependabot/pip/requests")
    sandbox.publish({"a.txt": "3"}, "feature")
    state = Repository(sandbox.check_out(), run).remote_state()
    assert (state.default_branch, state.commit) == ("trunk", commit)
    assert state.branches == {"dependabot/pip/requests": fixed}


def test_a_remote_without_a_default_branch_is_an_error(sandbox: Sandbox) -> None:
    with pytest.raises(FixError, match="default branch"):
        Repository(sandbox.check_out(), run).remote_state()


def test_files_come_from_the_remote_commit_and_not_from_the_working_tree(sandbox: Sandbox) -> None:
    sandbox.publish({"requirements.txt": "requests==1.0\n"})
    clone = sandbox.check_out()
    newest = sandbox.publish({"requirements.txt": "requests==1.1\n"})
    (clone / "requirements.txt").write_text("requests==9.9\n")
    (clone / "untracked.txt").write_text("requests==9.9\n")
    repository = Repository(clone, run)
    repository.fetch("main")
    files = repository.files(newest)
    assert files.read("requirements.txt") == "requests==1.1\n"
    assert files.read("untracked.txt") is None


def test_only_regular_files_are_read(sandbox: Sandbox) -> None:
    sandbox.publish({"folder/a.txt": "1"})
    commit = sandbox.publish_without_files(
        {
            "link.txt": ("120000", "/etc/hostname"),
            "*.txt": ("100644", "star"),
            ":(top)a": ("100644", "magic"),
        }
    )
    files = Repository(sandbox.check_out("--no-checkout"), run).files(commit)
    assert [files.read(path) for path in ("link.txt", "folder", "missing", "folder/b")] == [
        None,
        None,
        None,
        None,
    ]
    assert (files.read("*.txt"), files.read(":(top)a")) == ("star", "magic")


def test_a_fix_becomes_one_commit_on_top_of_the_default_branch(sandbox: Sandbox) -> None:
    base = sandbox.publish({"requirements.txt": LATIN, "other.txt": "1"})
    repository = Repository(sandbox.check_out(), run)
    text = repository.files(base).read("requirements.txt") or ""
    fix(repository, base, "requirements.txt", text.replace("1.0", "1.1"))
    assert sandbox.read("fix", "requirements.txt") == LATIN.replace(b"1.0", b"1.1")
    assert sandbox.changed("fix") == {"requirements.txt": "M"}
    assert sandbox.show("fix", "%s|%P|%an|%ce") == (
        f"Bump requests|{base}|github-actions[bot]|"
        "41898282+github-actions[bot]@users.noreply.github.com"
    )


def test_only_planned_files_are_committed(sandbox: Sandbox) -> None:
    base = sandbox.publish({"package.json": "{}", "other.txt": "1", "[a].txt": "1", "a.txt": "1"})
    repository = Repository(sandbox.check_out(), run)
    with repository.workspace(base) as workspace:
        for path in ("package.json", "other.txt", "a.txt", "new.lock", "[a].txt"):
            (workspace.folder / path).write_text("changed")
        (workspace.folder / "node_modules").mkdir()
        (workspace.folder / "node_modules/index.js").write_text("installed")
        planned = ["package.json", "[a].txt", "new.lock", "not-created.lock"]
        repository.push(workspace.commit(planned, "Bump"), "fix")
    assert sandbox.changed("fix") == {"package.json": "M", "[a].txt": "M", "new.lock": "A"}


def test_an_edit_that_changes_nothing_is_not_pushed(sandbox: Sandbox) -> None:
    base = sandbox.publish({"requirements.txt": "requests==1.0\n"})
    repository = Repository(sandbox.check_out(), run)
    with pytest.raises(FixError, match="changed nothing"):
        fix(repository, base, "requirements.txt", "requests==1.0\n")
    assert sandbox.branches() == {"main"}


def test_a_branch_that_appeared_in_the_meantime_is_not_overwritten(sandbox: Sandbox) -> None:
    base = sandbox.publish({"requirements.txt": "requests==1.0\n"})
    repository = Repository(sandbox.check_out(), run)
    Sandbox.git(sandbox.remote, "branch", "fix", base)
    with pytest.raises(CommandError):
        fix(repository, base, "requirements.txt", "requests==1.1\n")
    assert sandbox.show("fix", "%H") == base


def test_the_checkout_of_the_user_is_never_touched(sandbox: Sandbox) -> None:
    base = sandbox.publish({"requirements.txt": "requests==1.0\n", "notes.txt": "old"})
    clone = sandbox.check_out()
    Sandbox.git(clone, "checkout", "--quiet", "-b", "work")
    (clone / "notes.txt").write_text("unsaved")
    (clone / "draft.txt").write_text("draft")
    before = Sandbox.git(clone, "status", "--porcelain", "--branch")
    repository = Repository(clone, run)
    fix(repository, base, "requirements.txt", "requests==1.1\n")
    with pytest.raises(FixError), repository.workspace(base) as workspace:
        workspace.commit(["requirements.txt"], "Nothing")
    assert Sandbox.git(clone, "status", "--porcelain", "--branch") == before
    assert (clone / "requirements.txt").read_text() == "requests==1.0\n"
    assert (clone / "notes.txt").read_text() == "unsaved"
    assert len(Sandbox.git(clone, "worktree", "list").splitlines()) == 1


def test_a_shallow_checkout_is_enough(sandbox: Sandbox) -> None:
    sandbox.publish({"requirements.txt": "requests==1.0\n"})
    base = sandbox.publish({"other.txt": "2"})
    repository = Repository(sandbox.check_out("--depth=1"), run)
    fix(repository, base, "requirements.txt", "requests==1.1\n")
    assert sandbox.changed("fix") == {"requirements.txt": "M"}
