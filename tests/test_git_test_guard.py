"""Exercise the real Git executable without contacting a production repository."""
import os
import pathlib
import subprocess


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
    # file:// URI remote also remains usable under GIT_ALLOW_PROTOCOL=file
    assert git("remote", "set-url", "origin", remote.as_uri()).returncode == 0
    result_uri = git("push", "origin", "HEAD:refs/heads/test-only-uri")
    assert result_uri.returncode == 0, result_uri.stderr
    assert git("--git-dir", str(remote), "rev-parse", "refs/heads/test-only-uri").stdout == git("rev-parse", "HEAD").stdout


def test_guard_rewrites_all_expressible_github_forms_and_blocks_variants(tmp_path):
    """Findings 6 & 7: synthetic URLs, positive dead-local assertion, full insteadOf coverage + local-only transport."""
    repo_slug = "example-org/example-repo.git"
    env = {**os.environ, "GIT_ALLOW_PROTOCOL": "file"}
    assert os.environ.get("GIT_ALLOW_PROTOCOL") == "file"
    assert os.environ.get("GH_TOKEN") == "invalid-test-token"
    assert os.environ.get("GITHUB_TOKEN") == "invalid-test-token"

    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15)

    assert git("init", "--quiet", "-b", "main").returncode == 0
    assert git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
               "commit", "--quiet", "--allow-empty", "-m", "test only").returncode == 0
    assert git("remote", "add", "origin", f"https://github.com/{repo_slug}").returncode == 0

    # Derive the exact dead local root from GIT_CONFIG_KEY_0 (url.<dead>.insteadOf)
    key0 = os.environ["GIT_CONFIG_KEY_0"]
    assert key0.startswith("url.") and key0.endswith(".insteadOf")
    dead_root = key0.removeprefix("url.").removesuffix(".insteadOf")
    assert dead_root.endswith("/no-github/")
    expected_dead = dead_root + repo_slug

    rewritten_urls = [
        f"https://github.com/{repo_slug}",
        f"http://github.com/{repo_slug}",
        f"https://www.github.com/{repo_slug}",
        f"http://www.github.com/{repo_slug}",
        f"https://github.com:443/{repo_slug}",
        f"http://github.com:80/{repo_slug}",
        f"git@github.com:{repo_slug}",
        f"git@ssh.github.com:{repo_slug}",
        f"git@www.github.com:{repo_slug}",
        f"ssh://git@github.com/{repo_slug}",
        f"ssh://github.com/{repo_slug}",
        f"ssh://git@ssh.github.com/{repo_slug}",
        f"ssh://git@ssh.github.com:443/{repo_slug}",
        f"ssh://ssh.github.com/{repo_slug}",
        f"ssh://ssh.github.com:443/{repo_slug}",
        f"git://github.com/{repo_slug}",
        f"git://www.github.com/{repo_slug}",
    ]
    for url in rewritten_urls:
        assert git("remote", "set-url", "origin", url).returncode == 0
        assert git("remote", "get-url", "origin").stdout.strip() == expected_dead, url
        assert git("remote", "get-url", "--push", "origin").stdout.strip() == expected_dead, url
        result = git("push", "origin", "HEAD:refs/heads/test-only")
        assert result.returncode != 0, url
        assert "does not appear to be a git repository" in result.stderr, (url, result.stderr)

    # Variants git's prefix-based insteadOf cannot express (userinfo, mixed case, custom port) are blocked by layer 2
    layer2_urls = [
        f"https://u@github.com/{repo_slug}",
        f"https://GitHub.com/{repo_slug}",
        f"https://github.com:8443/{repo_slug}",
        f"ssh://u@GitHub.com/{repo_slug}",
    ]
    for url in layer2_urls:
        assert git("remote", "set-url", "origin", url).returncode == 0
        result = git("push", "origin", "HEAD:refs/heads/test-only")
        assert result.returncode != 0, url
        assert "not allowed" in result.stderr, (url, result.stderr)


def test_panel_git_helpers_preserve_guard_env(tmp_path, monkeypatch):
    """Finding 6: panel/yazici.py and panel/repo.py forward GIT_CONFIG_* and GIT_ALLOW_PROTOCOL when present."""
    import sys

    root = pathlib.Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from panel import repo, yazici

    # 1) When guard env is active (current pytest env), helpers forward all guard vars and rewrite GitHub URLs
    repo_env = repo._ortam()
    yazici_env = yazici._git_ortam()
    for helper_name, helper_env in (("panel.repo._ortam", repo_env), ("panel.yazici._git_ortam", yazici_env)):
        assert helper_env.get("GIT_CONFIG_COUNT") == os.environ["GIT_CONFIG_COUNT"], helper_name
        assert helper_env.get("GIT_CONFIG_KEY_0") == os.environ["GIT_CONFIG_KEY_0"], helper_name
        assert helper_env.get("GIT_CONFIG_VALUE_0") == os.environ["GIT_CONFIG_VALUE_0"], helper_name
        assert helper_env.get("GIT_ALLOW_PROTOCOL") == "file", helper_name

    key0 = os.environ["GIT_CONFIG_KEY_0"]
    dead_root = key0.removeprefix("url.").removesuffix(".insteadOf")
    repo_slug = "example-org/example-repo.git"
    expected_dead = dead_root + repo_slug

    work = tmp_path / "panel-work"
    work.mkdir()
    subprocess.run(["git", "init", "--quiet", "-b", "main"], cwd=work, check=True)
    subprocess.run(["git", "remote", "add", "origin", f"https://github.com/{repo_slug}"], cwd=work, check=True)

    yazici_push_url = yazici._git(work, "remote", "get-url", "--push", "origin").strip()
    assert yazici_push_url == expected_dead
    repo_push_url = repo.Depo(work, url=f"https://github.com/{repo_slug}")._git("remote", "get-url", "--push", "origin").strip()
    assert repo_push_url == expected_dead

    # 2) Production neutrality: when guard env vars are absent, helpers do not inject them
    with monkeypatch.context() as mp:
        for k in list(os.environ):
            if k.startswith("GIT_CONFIG_") or k == "GIT_ALLOW_PROTOCOL":
                mp.delenv(k, raising=False)
        for helper_name, helper_env in (("panel.repo._ortam", repo._ortam()), ("panel.yazici._git_ortam", yazici._git_ortam())):
            assert "GIT_CONFIG_COUNT" not in helper_env, helper_name
            assert "GIT_ALLOW_PROTOCOL" not in helper_env, helper_name
            assert not any(k.startswith("GIT_CONFIG_KEY_") or k.startswith("GIT_CONFIG_VALUE_") for k in helper_env), helper_name


def test_guard_active_across_collection_body_and_sessionfinish(tmp_path):
    """Finding 5: guard is installed before collection and remains active through test body and sessionfinish."""
    import json
    import sys

    root = pathlib.Path(__file__).resolve().parents[1]
    report_path = tmp_path / "lifecycle.json"
    probe_repo = tmp_path / "probe-repo"
    probe_repo.mkdir()
    subprocess.run(["git", "init", "--quiet", "-b", "main"], cwd=probe_repo, check=True)
    subprocess.run(
        ["git", "remote", "add", "origin", "https://github.com/example-org/example-repo.git"],
        cwd=probe_repo,
        check=True,
    )

    plugin_code = f'''
import json, os, pathlib, subprocess

REPO = pathlib.Path({str(probe_repo)!r})
REPORT = pathlib.Path({str(report_path)!r})
STATE = {{"events": {{}}, "collection_env": None}}

def _probe(env):
    safe = {{**env, "GIT_ALLOW_PROTOCOL": "file"}}
    fetch_u = subprocess.check_output(
        ["git", "remote", "get-url", "origin"], cwd=REPO, env=safe, text=True
    ).strip()
    push_u = subprocess.check_output(
        ["git", "remote", "get-url", "--push", "origin"], cwd=REPO, env=safe, text=True
    ).strip()
    return {{
        "fetch": fetch_u,
        "push": push_u,
        "allow_protocol": env.get("GIT_ALLOW_PROTOCOL"),
        "gh_token": env.get("GH_TOKEN"),
    }}

def pytest_collection_modifyitems(session, config, items):
    STATE["collection_env"] = os.environ.copy()
    STATE["events"]["collection"] = _probe(os.environ)

def pytest_runtest_call(item):
    STATE["events"]["body_inherited"] = _probe(os.environ)
    STATE["events"]["body_collection_env"] = _probe(STATE["collection_env"])

def pytest_sessionfinish(session, exitstatus):
    STATE["events"]["sessionfinish"] = _probe(os.environ)
    REPORT.write_text(json.dumps(STATE["events"]), encoding="utf-8")
'''
    (tmp_path / "guard_lifecycle_plugin.py").write_text(plugin_code, encoding="utf-8")

    # Strip outer guard env vars so the child pytest MUST rely solely on tests/conftest.py
    child_env = {
        k: v for k, v in os.environ.items()
        if not k.startswith("GIT_CONFIG_")
        and k not in ("GIT_ALLOW_PROTOCOL", "GH_TOKEN", "GITHUB_TOKEN", "GIT_TERMINAL_PROMPT")
    }
    child_env["PYTHONPATH"] = str(tmp_path) + (os.pathsep + child_env["PYTHONPATH"] if child_env.get("PYTHONPATH") else "")

    proc = subprocess.run(
        [
            sys.executable, "-B", "-m", "pytest",
            "-q", "-p", "no:cacheprovider", "-p", "guard_lifecycle_plugin",
            "tests/test_git_test_guard.py", "-k", "test_local_bare_push_still_works",
        ],
        cwd=root,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    events = json.loads(report_path.read_text(encoding="utf-8"))
    for phase in ("collection", "body_inherited", "body_collection_env", "sessionfinish"):
        ev = events[phase]
        assert "/no-github/example-org/example-repo.git" in ev["fetch"], (phase, ev)
        assert "/no-github/example-org/example-repo.git" in ev["push"], (phase, ev)
        assert ev["allow_protocol"] == "file", (phase, ev)
        assert ev["gh_token"] == "invalid-test-token", (phase, ev)
