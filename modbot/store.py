import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import aiohttp

from .dlc import DlcList, dlc_pages, parse_dlc
from .overrides import build_wiki
from .questions import QuestionMatcher
from .wiki import InvalidSummary, Wiki

log = logging.getLogger(__name__)

PAGES_DIR = "Pages/"
SUMMARY = PAGES_DIR + "SUMMARY.md"
SITEIGNORE = ".siteignore"
MAX_BYTES = 512 * 1024
TIMEOUT = aiohttp.ClientTimeout(total=20)


class FetchError(Exception):
    pass


@dataclass(frozen=True)
class File:
    text: str | None  # None = 404
    etag: str | None = None


# (url, etag) -> File, or None on a 304
Fetcher = Callable[[str, str | None], Awaitable[File | None]]


async def http_fetch(url: str, etag: str | None) -> File | None:
    headers = {"User-Agent": "modbot"}
    if etag:
        headers["If-None-Match"] = etag
    try:
        async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
            async with session.get(url, headers=headers) as response:
                if response.status == 304 and etag:
                    return None
                if response.status == 404:
                    return File(None)
                if response.status != 200:
                    raise FetchError(f"HTTP {response.status}")
                body = bytearray()
                async for chunk in response.content.iter_chunked(16 * 1024):
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise FetchError(f"file is larger than {MAX_BYTES // 1024} KiB")
                return File(body.decode("utf-8-sig"), response.headers.get("ETag"))
    except UnicodeDecodeError as exc:
        raise FetchError("file is not UTF-8 text") from exc
    except (aiohttp.ClientError, TimeoutError, OSError) as exc:
        raise FetchError(f"{type(exc).__name__}: {exc}") from exc


@dataclass(frozen=True)
class RefreshResult:
    ok: bool
    message: str


class WikiStore:
    def __init__(self, source_url: str, overrides_path: str, wiki_url: str, cache_dir: Path,
                 fetch: Fetcher = http_fetch):
        self.source_url = source_url
        self.overrides_path = overrides_path
        self.wiki_url = wiki_url
        self.wiki = Wiki()
        self.matcher = QuestionMatcher(self.wiki)
        self.dlc: dict[str, DlcList] = {}  # "ak" -> list
        self._files: dict[str, File] = {}
        self._cache_file = cache_dir / "wiki.json"
        self._fetch = fetch
        self._lock = asyncio.Lock()

    def _use(self, files: dict[str, File]) -> None:
        def text(path: str) -> str:
            return files[path].text or "" if path in files else ""

        wiki = self._build(files)
        dlc = {prefix: DlcList(page.section or prefix.upper(), page, parse_dlc(text(PAGES_DIR + page.path)))
               for prefix, page in dlc_pages(wiki).items()}
        self.dlc = {prefix: d for prefix, d in dlc.items() if d.items}
        self.wiki, self.matcher, self._files = wiki, QuestionMatcher(wiki), files

    def _build(self, files: dict[str, File]) -> Wiki:
        def text(path: str) -> str:
            return files[path].text or "" if path in files else ""

        return build_wiki(text(SUMMARY), text(SITEIGNORE), text(self.overrides_path), self.wiki_url,
                          self.overrides_path.removeprefix(PAGES_DIR))

    def load_cache(self) -> None:
        try:
            data = json.loads(self._cache_file.read_text(encoding="utf-8"))
            if data["source"] != self.source_url:
                log.info("The cache is for another repository or branch, not using it")
                return
            self._use({path: File(f["text"], f["etag"]) for path, f in data["files"].items()})
        except FileNotFoundError:
            log.info("No cached page list yet")
        except (OSError, ValueError, KeyError, TypeError, AttributeError, InvalidSummary) as exc:
            log.error("Ignoring unreadable cache %s: %s", self._cache_file, exc)
        else:
            log.info("Loaded %d pages from the cache", len(self.wiki.pages))

    async def _get(self, path: str, force: bool) -> File:
        known = self._files.get(path)
        etag = known.etag if known and not force else None
        return await self._fetch(f"{self.source_url}/{quote(path)}", etag) or known

    async def refresh(self, force: bool = False) -> RefreshResult:
        async with self._lock:
            paths = (SUMMARY, SITEIGNORE, self.overrides_path)
            results = await asyncio.gather(*(self._get(p, force) for p in paths), return_exceptions=True)
            files: dict[str, File] = {}
            for path, result in zip(paths, results):
                if isinstance(result, FetchError):
                    if path != self.overrides_path:
                        return self._failed(f"Could not fetch {path}: {result}")
                    # it's optional, don't block the page list over it
                    log.warning("Could not fetch %s: %s. Using the previous version", path, result)
                    result = self._files.get(path, File(None))
                elif isinstance(result, BaseException):
                    raise result
                files[path] = result
            # the other two are allowed to 404
            if files[SUMMARY].text is None:
                return self._failed(f"{SUMMARY} does not exist in {self.source_url}")

            # DLC lists are optional too, and which pages they are depends on SUMMARY.md
            try:
                extra = [PAGES_DIR + p.path for p in dlc_pages(self._build(files)).values()]
            except InvalidSummary as exc:
                return self._failed(str(exc))
            for path, result in zip(extra, await asyncio.gather(
                    *(self._get(p, force) for p in extra), return_exceptions=True)):
                if isinstance(result, FetchError):
                    log.warning("Could not fetch %s: %s. Using the previous version", path, result)
                    result = self._files.get(path, File(None))
                elif isinstance(result, BaseException):
                    raise result
                files[path] = result

            old_texts = {path: f.text for path, f in self._files.items()}
            if {path: f.text for path, f in files.items()} == old_texts:
                log.debug("Page list not modified")
                return RefreshResult(True, self._summary("No changes"))
            try:
                self._use(files)
            except InvalidSummary as exc:
                return self._failed(str(exc))
            self._save()
            for warning in self.wiki.warnings:
                log.warning("%s: %s", self.overrides_path, warning)
            log.info("Loaded %d pages from GitHub (overrides page: %s)", len(self.wiki.pages),
                     "none" if files[self.overrides_path].text is None else "yes")
            return RefreshResult(True, self._summary("Updated"))

    def _summary(self, what: str) -> str:
        message = f"{what}: {len(self.wiki.pages)} pages."
        if self.wiki.collections:
            message += f" {len(self.wiki.collections)} collections."
        for d in self.dlc.values():
            message += f" {len(d.items)} {d.game} DLC."
        if self.wiki.warnings:
            message += f"\nProblems in `{self.overrides_path}`:\n" + "\n".join(
                f"- {w}" for w in self.wiki.warnings)
        return message

    def _failed(self, reason: str) -> RefreshResult:
        kept = f"the last good list ({len(self.wiki.pages)} pages)"
        log.error("%s. Keeping %s", reason, kept)
        return RefreshResult(False, f"{reason}\nStill using {kept}.")

    def _save(self) -> None:
        files = {path: {"text": f.text, "etag": f.etag} for path, f in self._files.items()}
        tmp = self._cache_file.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"source": self.source_url, "files": files}), encoding="utf-8")
            os.replace(tmp, self._cache_file)
        except OSError as exc:
            log.error("Could not write the cache %s: %s", self._cache_file, exc)
