import asyncio
import logging

import pytest
from aiohttp import web
from conftest import BASE, DLC_PAGE, SITEIGNORE, SUMMARY

from modbot import store as store_module
from modbot.store import File, FetchError, WikiStore, http_fetch

SOURCE = "https://raw.example/repo/main"
OVERRIDES = "Pages/bot-commands.md"
DLC = "Pages/batman-arkham-knight/useful-knowledge/list-of-dlc-folders.md"
TABLE = "| Page | Extra commands |\n|---|---|\n| Audio | wwise |"


class FakeGitHub:
    def __init__(self):
        self.files = {"Pages/SUMMARY.md": SUMMARY, ".siteignore": SITEIGNORE}
        self.requests = []

    async def __call__(self, url, etag):
        path = url.removeprefix(SOURCE + "/")
        self.requests.append((path, etag))
        content = self.files.get(path)
        if isinstance(content, Exception):
            raise content
        if content is None:
            return File(None)
        new = f'"{hash(content)}"'
        return None if new == etag else File(content, new)


@pytest.fixture
def github():
    return FakeGitHub()


def make(tmp_path, github, source=SOURCE):
    return WikiStore(source, OVERRIDES, BASE, tmp_path, github)


def refresh(store, **kwargs):
    return asyncio.run(store.refresh(**kwargs))


def test_missing_overrides_page_is_normal_and_quiet(tmp_path, github, caplog):
    store = make(tmp_path, github)
    with caplog.at_level(logging.INFO):
        assert refresh(store).ok
        first = len(caplog.records)
        for _ in range(5):
            assert refresh(store).message == "No changes: 78 pages."
    assert len(caplog.records) == first
    assert not [r for r in caplog.records if r.levelno > logging.INFO]
    assert "404" not in caplog.text
    assert store.wiki.lookup("mesh")


def test_etags(tmp_path, github):
    store = make(tmp_path, github)
    refresh(store)
    assert all(etag is None for _, etag in github.requests)
    github.requests.clear()
    refresh(store)
    assert {path: bool(etag) for path, etag in github.requests} == {
        "Pages/SUMMARY.md": True, ".siteignore": True, OVERRIDES: False, DLC: False}
    github.requests.clear()
    refresh(store, force=True)
    assert all(etag is None for _, etag in github.requests)


def test_overrides_page_appears_changes_fails_and_disappears(tmp_path, github, caplog):
    store = make(tmp_path, github)
    refresh(store)
    assert not store.wiki.lookup("wwise")
    github.files[OVERRIDES] = TABLE
    assert refresh(store).ok and store.wiki.lookup("wwise")
    github.files[OVERRIDES] = FetchError("HTTP 500")
    github.files["Pages/SUMMARY.md"] = SUMMARY + "* [Brand New](brand-new.md)\n"
    assert refresh(store).ok
    assert store.wiki.lookup("wwise") and store.wiki.lookup("brand-new")
    github.files[OVERRIDES] = TABLE + "\n| Nonsense | x |"
    assert "Nonsense" in refresh(store).message and "Nonsense" in caplog.text
    del github.files[OVERRIDES]
    assert refresh(store).ok and not store.wiki.lookup("wwise")


def test_missing_siteignore_means_no_rules(tmp_path, github):
    del github.files[".siteignore"]
    store = make(tmp_path, github)
    assert refresh(store).ok and len(store.wiki.pages) == 99


@pytest.mark.parametrize("path, failure", [
    ("Pages/SUMMARY.md", FetchError("HTTP 503")), ("Pages/SUMMARY.md", None), ("Pages/SUMMARY.md", ""),
    ("Pages/SUMMARY.md", "<html>oops</html>"), (".siteignore", FetchError("HTTP 503")),
])
def test_failure_keeps_last_good_copy_in_memory_and_on_disk(tmp_path, github, caplog, path, failure):
    store = make(tmp_path, github)
    refresh(store)
    good, github.files[path] = github.files[path], failure
    assert not refresh(store).ok
    assert "Keeping the last good list (78 pages)" in caplog.text
    assert store.wiki.lookup("mesh") and store.matcher.match("how do meshes work").matches

    restarted = make(tmp_path, github)
    restarted.load_cache()
    assert not refresh(restarted).ok
    assert len(restarted.wiki.pages) == 78

    github.files[path] = good
    assert refresh(store).ok


def test_cache_of_another_repository_is_not_used(tmp_path, github):
    refresh(make(tmp_path, github))
    store = make(tmp_path, github, source="https://raw.example/fork/main")
    store.load_cache()
    assert not store.wiki.pages


@pytest.mark.parametrize("content", [
    None, "", "{", "[]", "{}", f'{{"source": "{SOURCE}", "files": 5}}', f'{{"source": "{SOURCE}", "files": {{}}}}',
])
def test_missing_or_corrupt_cache_is_survivable(tmp_path, github, content):
    if content is not None:
        (tmp_path / "wiki.json").write_text(content)
    store = make(tmp_path, github)
    store.load_cache()
    assert not store.wiki.pages
    assert refresh(store).ok and store.wiki.pages


def test_unwritable_cache_still_updates(tmp_path, github):
    assert refresh(make(tmp_path / "missing", github)).ok


def test_http_fetch_against_a_real_server(monkeypatch):
    monkeypatch.setattr(store_module, "MAX_BYTES", 1000)

    async def good(request):
        if request.headers.get("If-None-Match") == '"abc"':
            return web.Response(status=304)
        return web.Response(text="hello", headers={"ETag": '"abc"'})

    async def big(_):
        return web.Response(text="x" * 2000)

    async def binary(_):
        return web.Response(body=b"\xff\xfe\xff")

    async def broken(_):
        return web.Response(status=503)

    async def scenario():
        app = web.Application()
        app.add_routes([web.get("/good", good), web.get("/big", big), web.get("/binary", binary),
                        web.get("/broken", broken)])
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        base = "http://127.0.0.1:%d" % runner.addresses[0][1]
        try:
            assert await http_fetch(base + "/good", None) == File("hello", '"abc"')
            assert await http_fetch(base + "/good", '"abc"') is None
            assert await http_fetch(base + "/missing", None) == File(None)
            for path, message in (("/broken", "HTTP 503"), ("/big", "larger"), ("/binary", "UTF-8")):
                with pytest.raises(FetchError, match=message):
                    await http_fetch(base + path, None)
        finally:
            await runner.cleanup()
        with pytest.raises(FetchError):  # server's gone
            await http_fetch(base + "/good", None)

    asyncio.run(scenario())


def test_dlc_list_is_loaded(tmp_path, github):
    github.files[DLC] = DLC_PAGE
    store = make(tmp_path, github)
    result = refresh(store)
    assert result.ok and "41 Batman: Arkham Knight DLC" in result.message
    assert store.dlc["ak"].find("401630")[0].name == "Catwoman's Revenge"
    cached = make(tmp_path, github)
    cached.load_cache()
    assert len(cached.dlc["ak"].items) == 41


def test_a_broken_dlc_page_does_not_block_the_rest(tmp_path, github):
    github.files[DLC] = DLC_PAGE
    store = make(tmp_path, github)
    refresh(store)
    github.files[DLC] = FetchError("HTTP 500")
    github.files["Pages/SUMMARY.md"] = SUMMARY + "\n* [New](new.md)\n"
    result = refresh(store)
    assert result.ok and len(store.dlc["ak"].items) == 41 and store.wiki.lookup("new")
