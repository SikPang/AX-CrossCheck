"""Keep provider tool evidence separate from A's claim verification."""

from urllib.parse import urlsplit

SEARCH = {"search", "WebSearch"}
FETCH = {"open_page", "WebFetch"}
MAX_SOURCES = 24
MAX_CALLS = 16


def usable_url(value):
    if (
        not isinstance(value, str) or len(value) > 4096
        or any(char.isspace() or ord(char) < 32 for char in value)
    ):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ("http", "https") and parsed.hostname and parsed.username is None:
            return value
    except ValueError:
        pass
    return None


def summarize_web(calls, citations, provider_sources):
    sources = {}

    def add_source(item, evidence):
        if not isinstance(item, dict) or not (url := usable_url(item.get("url"))):
            return None
        title = item.get("title")
        fallback = url[:240]
        entry = sources.setdefault(url, {"url": url, "title": fallback, "evidence": []})
        if isinstance(title, str) and title.strip() and entry["title"] == fallback:
            entry["title"] = title.strip()[:240]
        if evidence not in entry["evidence"]:
            entry["evidence"].append(evidence)
        return url

    for citation in citations:
        add_source(citation, "answer_citation")
    search_performed = page_fetch_performed = False
    observations = []
    for call in calls:
        action, status = call["action"], call["status"]
        target = call.get("target")
        target_url = usable_url(target.get("url")) if isinstance(target, dict) else None
        if status == "completed":
            search_performed |= action in SEARCH
            page_fetch_performed |= action in FETCH and target_url is not None
            if action in SEARCH:
                for item in call.get("sources", ()):
                    add_source(item, "search_result")
            elif action in FETCH:
                add_source(target, "page_fetch")
            elif action == "find_in_page":
                add_source(target, "find_in_page")
        if len(observations) < MAX_CALLS:
            observation = {"action": action, "status": status}
            if target_url:
                observation["target_url"] = target_url
            observations.append(observation)
    for item in provider_sources:
        add_source(item, "provider_source")
    return list(sources.values())[:MAX_SOURCES], {
        "search_performed": search_performed,
        "page_fetch_performed": page_fetch_performed,
        "calls": observations,
        "calls_truncated": len(calls) > MAX_CALLS,
        "claim_status": "not_verified_by_worker",
    }
