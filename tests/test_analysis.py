import json

import pytest
from fakes import QUOTE, REDUCE_JSON, FakeLLM, map_json, provider_error

from buddy.analysis import prompts
from buddy.analysis.chunker import chunk_session, estimate_tokens
from buddy.analysis.cleaner import clean_session
from buddy.analysis.map_reduce import analyze
from buddy.analysis.merge import merge_action_items, timestamp_key
from buddy.analysis.models import ChunkResult
from buddy.analysis.verify import owner_supported, verify_items
from buddy.core.cancel import CancelToken
from buddy.core.errors import Cancelled, ProviderError
from buddy.core.results import ActionItem
from buddy.core.schema import Segment, Session


def doc(n_segments=3, text=None, source="document"):
    segs = [Segment(timestamp=f"Page {i}", speaker_or_section=f"Sec {i}",
                    text=text or f"Paragraph {i}. {QUOTE}. More filler words here.") for i in range(1, n_segments + 1)]
    return Session(source_type=source, title="Doc", segments=segs)


# ---- cleaner
def test_cleaner_live_merges_and_strips_fillers():
    s = Session(source_type="live_meeting", title="m", segments=[
        Segment(timestamp="00:00:01", speaker_or_section="Remote", text="Um, so we ship Monday."),
        Segment(timestamp="00:00:05", speaker_or_section="Remote", text="uh the budget is fine"),
        Segment(timestamp="00:00:09", speaker_or_section="You", text="Okay."),
        Segment(timestamp="00:00:10", speaker_or_section="You", text="hmm"),
    ])
    c = clean_session(s)
    assert [x.speaker_or_section for x in c.segments] == ["Remote", "You"]
    assert c.segments[0].text == "so we ship Monday. the budget is fine"
    assert c.segments[0].timestamp == "00:00:01"


def test_cleaner_never_rewords_documents():
    s = doc(1, text="Um is a word.\n\n\n\nSecond   para.")
    assert clean_session(s).segments[0].text == "Um is a word.\n\nSecond para."


# ---- chunker
def test_chunker_boundaries_overlap_and_size():
    s = doc(40, text="word " * 50)
    chunks = chunk_session(s, target_tokens=800, overlap_tokens=150)
    assert len(chunks) > 3
    assert all(c.tokens <= 800 for c in chunks)
    for a, b in zip(chunks, chunks[1:]):
        assert b.segments[0] in a.segments  # overlap repeats the tail
    covered = {seg.timestamp for c in chunks for seg in c.segments}
    assert covered == {f"Page {i}" for i in range(1, 41)}


def test_chunker_splits_oversized_segment_without_losing_text():
    big = ". ".join(f"Sentence number {i} is here" for i in range(400)) + "."
    s = Session(source_type="document", title="t", segments=[Segment(timestamp="Page 1", speaker_or_section="A", text=big)])
    chunks = chunk_session(s, target_tokens=600, overlap_tokens=50)
    joined = " ".join(seg.text for c in chunks for seg in c.segments)
    assert "Sentence number 0 " in joined and "Sentence number 399 " in joined
    assert all(estimate_tokens(c.text) <= 600 for c in chunks)


def test_chunker_rejects_bad_overlap():
    with pytest.raises(ValueError):
        chunk_session(doc(1), 100, 100)


# ---- models
def test_chunk_result_is_lenient_but_not_empty():
    r = ChunkResult.model_validate({"summary": "s", "takeaways": None, "action_items": [
        {"task": "do it", "owner": "null", "verified": True}, {"task": ""}, "junk"]})
    assert r.takeaways == [] and len(r.action_items) == 1
    assert r.action_items[0].owner is None and r.action_items[0].verified is False
    with pytest.raises(ValueError):
        ChunkResult.model_validate({})


# ---- merge
def test_merge_dedupes_sorts_and_keeps_distinct_owners():
    a = ActionItem(task="Send the report to the client", timestamp="Page 3")
    b = ActionItem(task="send report to the client.", owner="Dana", quote="send report to client", timestamp="Page 3")
    c = ActionItem(task="Send the report to the client", owner="Omar", timestamp="Page 3")
    d = ActionItem(task="Book the venue", timestamp="Page 1")
    out = merge_action_items([a, b, c, d])
    assert [i.task for i in out][0] == "Book the venue"
    assert len(out) == 3 and any(i.owner == "Dana" and i.quote for i in out)


def test_timestamp_key():
    assert timestamp_key("00:01:15") == 75 and timestamp_key("Page 12") == 12
    assert timestamp_key("Section 2") == 2 and timestamp_key(None) == float("inf")


# ---- verify
def test_verify_exact_fuzzy_and_hallucinated():
    s = doc(2)
    items = [
        ActionItem(task="a", quote=QUOTE, timestamp="Page 2"),
        ActionItem(task="b", quote="dana will send the signed contract to legal by friday!!"),
        ActionItem(task="c", quote="Marketing will launch the rocket on Mars next week"),
        ActionItem(task="d", quote="short"),
        ActionItem(task="e"),
    ]
    out = verify_items(items, s)
    assert [i.verified for i in out] == [True, True, False, False, False]
    assert out[0].timestamp == "Page 2"


def test_owner_supported():
    assert owner_supported("Dana", "Dana said hi")
    assert owner_supported("Dana Lee", "x", "Lee and Dana")
    assert not owner_supported("Omar", "Dana said hi")
    assert not owner_supported(None, "x")


# ---- map_reduce
def test_analyze_happy_path_single_chunk():
    llm = FakeLLM()
    r = analyze(doc(2), llm)
    assert llm.count("map") == 1 and llm.count("reduce") == 0
    assert len(r.action_items) == 1 and r.action_items[0].verified and r.action_items[0].owner == "Dana"
    assert r.warnings == []


def test_analyze_multi_chunk_dedupes_overlap_and_reduces():
    llm = FakeLLM()
    r = analyze(doc(30, text="filler " * 150 + QUOTE + "."), llm, target_tokens=600, overlap_tokens=100)
    assert llm.count("map") > 3 and llm.count("reduce") == 1
    assert len(r.action_items) == 1  # same task in every chunk collapses
    assert r.executive_summary == "Final summary." and r.key_takeaways == ["Top point"]


def test_analyze_drops_unsupported_owner_and_flags_fake_quote():
    def h(kind, user, n):
        if kind == "map":
            return map_json(action_items=[{"task": "Ship it", "owner": "Zed", "quote": "Nobody said this sentence anywhere"}])
        return REDUCE_JSON
    r = analyze(doc(2), FakeLLM(h))
    assert r.action_items[0].owner is None and r.action_items[0].verified is False


def test_analyze_retries_bad_json_once_then_succeeds():
    def h(kind, user, n):
        return "not json" if (kind == "map" and n == 1) else (map_json() if kind == "map" else REDUCE_JSON)
    llm = FakeLLM(h)
    r = analyze(doc(1), llm)
    assert llm.count("map") == 2 and llm.count("bullets") == 0 and r.warnings == []
    assert "rejected" in llm.calls[1][1]


def test_analyze_falls_back_to_bullets_and_warns():
    def h(kind, user, n):
        return "- fallback point one\n- fallback point two" if kind == "bullets" else "garbage"
    llm = FakeLLM(h)
    r = analyze(doc(1), llm)
    assert llm.count("map") == 2 and llm.count("bullets") == 1
    assert r.action_items == [] and any("fallback" in w for w in r.warnings)
    assert r.key_takeaways == ["fallback point one", "fallback point two"]


def test_analyze_hierarchical_reduce():
    def h(kind, user, n):
        if kind == "map":
            return map_json(summary="S " * 600, action_items=[])
        return REDUCE_JSON
    llm = FakeLLM(h)
    analyze(doc(40, text="x " * 400), llm, target_tokens=600, overlap_tokens=50)
    assert llm.count("condense") >= 1 and llm.count("reduce") == 1


def test_analyze_reduce_failure_falls_back_with_warning():
    def h(kind, user, n):
        return map_json() if kind == "map" else "nope"
    r = analyze(doc(30, text="filler " * 150), FakeLLM(h), target_tokens=600, overlap_tokens=100)
    assert any("executive summary" in w for w in r.warnings) and r.executive_summary


def test_analyze_skips_one_failed_chunk_but_aborts_on_two_in_a_row():
    def one(kind, user, n):
        return provider_error() if n == 2 else default_ok(kind)
    r = analyze(doc(30, text="filler " * 150), FakeLLM(one), target_tokens=600, overlap_tokens=100)
    assert any("skipped" in w for w in r.warnings)

    def two(kind, user, n):
        return provider_error() if n in (2, 3) else default_ok(kind)
    with pytest.raises(ProviderError):
        analyze(doc(30, text="filler " * 150), FakeLLM(two), target_tokens=600, overlap_tokens=100)


def default_ok(kind):
    return map_json() if kind == "map" else REDUCE_JSON


def test_analyze_honours_cancel():
    tok = CancelToken()
    tok.cancel()
    with pytest.raises(Cancelled):
        analyze(doc(1), FakeLLM(), cancel=tok)


def test_analyze_reports_progress():
    seen = []
    analyze(doc(1), FakeLLM(), on_progress=seen.append)
    assert {p.stage for p in seen} == {"map", "reduce", "verify"}


def test_prompts_json_schema_mentions_keys():
    s = prompts.map_system("document")
    assert all(k in s for k in ("summary", "takeaways", "action_items", "quote", "open_questions_or_risks"))
    json.loads(prompts._SCHEMA_REDUCE.replace('"one paragraph of 4-8 sentences"', '"x"').replace("[\"the 5-8 most important points, most important first\"]", "[]"))
