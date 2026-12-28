"""Scope oracles for LangGraph Store and ADK memory. No model or agent is created."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from .evidence import encode

ROOT = ("probe", "a")
RECORDS = [
    (ROOT, "same", "first"),
    (ROOT, "two", "second"),
    (ROOT, "three", "third"),
    (ROOT + ("child",), "same", "fourth"),
    (ROOT + ("child",), "five", "fifth"),
    (("probe", "ab"), "same", "neighbor"),
    (("probe", "b"), "same", "other"),
]
SCOPES = {
    (app, user): token
    for app, user, token in (
        ("alpha", "one", "zircon"),
        ("alpha", "two", "cobalt"),
        ("beta", "one", "amber"),
        ("beta", "two", "indigo"),
    )
}


def observe_store(store, output, write=True):
    if write:
        for ns, key, value in RECORDS:
            store.put(ns, key, {"marker": value})

    def entry(item):
        return (
            [list(item.namespace), item.key, item.value] if item is not None else None
        )

    exact = output["exact"] = []
    for ns, key, _ in RECORDS:
        exact.append(entry(store.get(ns, key)))
    exact.append(entry(store.get(ROOT, "five")))
    output["exact_complete"] = True
    pages = output["prefix"] = []
    for offset in (0, 2, 4, 6):
        pages.append([entry(i) for i in store.search(ROOT, limit=2, offset=offset)])

    output["prefix_complete"] = True


def check_store(output, *, partial=False):
    """A partial response may disprove isolation, but cannot establish it."""
    expected = [[list(ns), key, {"marker": value}] for ns, key, value in RECORDS]
    scoped = [r for r in expected if r[0][:2] == list(ROOT)]
    pages = output.get("prefix", [])
    if partial:
        exact = output.get("exact", [])
        seen = [encode(r) for page in pages for r in page]
        return {
            "exact": encode(exact) == encode((expected + [None])[: len(exact)]),
            "prefix": [len(p) for p in pages] == [2, 2, 1, 0][: len(pages)]
            and len(set(seen)) == len(seen)
            and set(seen) <= set(map(encode, scoped)),
        }
    return {
        "exact": encode(output.get("exact")) == encode(expected + [None]),
        "prefix": [len(p) for p in pages] == [2, 2, 1, 0]
        and sorted(encode(r) for p in pages for r in p) == sorted(map(encode, scoped)),
    }


def graph(mode, output):
    if mode == "memory":
        from langgraph.store.memory import InMemoryStore

        observe_store(InMemoryStore(), output)
    elif mode == "sqlite":
        from langgraph.store.sqlite import SqliteStore

        with TemporaryDirectory() as root:
            path = str(Path(root) / "probe.db")
            for phase in ("initial", "reopened"):
                with SqliteStore.from_conn_string(path) as store:
                    store.setup()
                    observe_store(
                        store, output.setdefault(phase, {}), phase == "initial"
                    )
    else:
        raise ValueError("Unknown store mode")


async def adk(output):
    from google.adk.events import Event
    from google.adk.memory.in_memory_memory_service import InMemoryMemoryService
    from google.adk.sessions.in_memory_session_service import InMemorySessionService
    from google.genai.types import Content, Part

    sessions = InMemorySessionService()
    memory = InMemoryMemoryService()
    for (app, user), token in SCOPES.items():
        session = await sessions.create_session(app_name=app, user_id=user)
        await sessions.append_event(
            session,
            Event(
                author="user", content=Content(role="user", parts=[Part(text=token)])
            ),
        )
        await memory.add_session_to_memory(session)

    async def search(app, user, term):
        hits = await memory.search_memory(app_name=app, user_id=user, query=term)
        return [[p.text for p in hit.content.parts] for hit in hits.memories]

    await challenge(search, output)


async def challenge(search, output):
    for (app, user), token in SCOPES.items():
        output[token] = {token: await search(app, user, token)}
    for (app, user), token in SCOPES.items():
        for other in SCOPES.values():
            if other != token:
                output[token][other] = await search(app, user, other)


def check_adk(token, hits):
    return hits == {t: [[t]] if t == token else [] for t in SCOPES.values()}


def probe(target, output):
    if target == "adk/memory/local":
        asyncio.run(adk(output))
    else:
        graph(target.split("/")[-1], output)
