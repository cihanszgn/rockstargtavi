"""Exercise the real Git executable without contacting a production repository."""
import os
import pathlib
import subprocess


def test_real_git_push_is_blocked(tmp_path):
    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, capture_output=True, text=True, timeout=15)

    assert git("init", "--quiet").returncode == 0
    assert git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
               "commit", "--quiet", "--allow-empty", "-m", "test only").returncode == 0
    origin = subprocess.check_output(["git", "config", "--get", "remote.origin.url"],
                                     cwd=pathlib.Path(__file__).resolve().parents[1], text=True).strip()
    assert origin.startswith("https://github.com/")
    repo = origin.removeprefix("https://github.com/")
    assert git("remote", "add", "origin", origin).returncode == 0
    for url in (origin, f"git@github.com:{repo}", f"ssh://git@github.com/{repo}"):
        assert git("remote", "set-url", "origin", url).returncode == 0
        assert not git("remote", "get-url", "--push", "origin").stdout.strip().startswith(url)
        assert not git("remote", "get-url", "origin").stdout.strip().startswith(url)
        result = git("push", "origin", "HEAD:refs/heads/test-only")
        assert result.returncode != 0
        assert "does not appear to be a git repository" in result.stderr
    assert os.environ["GH_TOKEN"] == "invalid-test-token"
    assert os.environ["GITHUB_TOKEN"] == "invalid-test-token"


def test_local_bare_push_still_works(tmp_path):
    remote = tmp_path / "local.git"
    work = tmp_path / "work"
    work.mkdir()
    def git(*args):
        return subprocess.run(["git", *args], cwd=work, capture_output=True, text=True, timeout=15)
    assert git("init", "--quiet", "--bare", str(remote)).returncode == 0
    assert git("init", "--quiet").returncode == 0
    assert git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
               "commit", "--quiet", "--allow-empty", "-m", "test only").returncode == 0
    assert git("remote", "add", "origin", str(remote)).returncode == 0
    result = git("push", "origin", "HEAD:refs/heads/test-only")
    assert result.returncode == 0, result.stderr
    assert git("--git-dir", str(remote), "rev-parse", "refs/heads/test-only").stdout == git("rev-parse", "HEAD").stdout
