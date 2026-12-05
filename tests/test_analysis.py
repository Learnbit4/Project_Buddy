import json

import pytest
from fakes import QUOTE, REDUCE_JSON, FakeLLM, map_json, provider_error

from buddy.analysis import prompts
from buddy.analysis.chunker import chunk_session, estimate_tokens
from buddy.analysis.cleaner import clean_session
from buddy.analysis.map_reduce import analyze
from buddy.analysis.merge import merge_action_items, sort_by_timestamp, timestamp_key
from buddy.analysis.models import ChunkResult
from buddy.analysis.quality import loop_share, transcript_warnings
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
    assert c.segments[0].text == "So we ship Monday. The budget is fine"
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
    out = sort_by_timestamp(merge_action_items([a, b, c, d]))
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


def test_cleaner_does_not_merge_across_long_gaps_or_long_runs():
    segs = [Segment(timestamp="00:00:00", speaker_or_section="Remote", text="First point."),
            Segment(timestamp="00:02:00", speaker_or_section="Remote", text="Much later point."),
            Segment(timestamp="00:02:10", speaker_or_section="Remote", text="x" * 900)]
    out = clean_session(Session(source_type="live_meeting", title="m", segments=segs)).segments
    assert [s.timestamp for s in out] == ["00:00:00", "00:02:00", "00:02:10"]


def test_map_prompt_forbids_internal_wording_in_summaries():
    for kind in ("document", "live_meeting"):
        assert 'Never use the words "chunk"' in prompts.map_system(kind)


def test_cleaner_restores_capital_after_removed_filler_only():
    s = Session(source_type="live_meeting", title="m", segments=[
        Segment(timestamp="00:00:01", speaker_or_section="Remote", text="Yes, I will send it by Friday. Uh, but legal must review."),
        Segment(timestamp="00:00:02", speaker_or_section="You", text="we continue from before, e.g. the plan.")])
    out = clean_session(s).segments
    assert out[0].text == "Yes, I will send it by Friday. But legal must review."
    assert out[1].text == "we continue from before, e.g. the plan."  # no filler removed: untouched


def test_analysis_records_chunk_count_and_report_shows_it():
    import pymupdf
    from buddy.export.pdf_report import render_report

    r1 = analyze(doc(2), FakeLLM())
    assert r1.chunks == 1
    rn = analyze(doc(30, text="filler " * 150 + QUOTE + "."), FakeLLM(), target_tokens=600, overlap_tokens=100)
    assert rn.chunks > 3
    text = "".join(p.get_text() for p in pymupdf.open(stream=render_report(doc(2), rn, model="gemini-x"), filetype="pdf"))
    assert f"analyzed in {rn.chunks} chunks with gemini-x" in text
    assert "analyzed in 1 chunk" in "".join(p.get_text() for p in pymupdf.open(stream=render_report(doc(2), r1), filetype="pdf"))


# ---- regression: the 10 rows Gemini produced for the 4-chunk synthetic meeting (real report), expected 5
REAL_ROWS = [
    ("send the signed contract to legal", "Dana", "by Friday", "00:00:19"),
    ("update the budget spreadsheet", "You", "before Wednesday's call", "00:04:04"),
    ("send the revised headcount numbers to finance", "Priya", "on Monday", "00:01:16"),
    ("update the budget spreadsheet before Wednesday's call", None, "before Wednesday's call", "00:01:08"),
    ("email the client about the new March date", "You", "tomorrow morning", "00:02:11"),
    ("book the venue for the offsite", "Omar", "by the fifteenth", "00:03:05"),
    ("sends the contract to legal on Friday", "Dana", "Friday", "00:03:54"),
    ("books the venue by the fifteenth", "Omar", "by the fifteenth", "00:03:54"),
    ("update the budget spreadsheet and email the client", None, None, "00:04:04"),
    ("sends the headcount to finance Monday", "Priya", "Monday", "00:04:11"),
]


def test_real_multichunk_output_collapses_to_five_tasks_in_time_order():
    items = [ActionItem(task=t, owner=o, deadline_or_context=d, timestamp=ts, quote="q" * 20) for t, o, d, ts in REAL_ROWS]
    out = sort_by_timestamp(merge_action_items(items))
    assert [(i.timestamp, i.owner) for i in out] == [
        ("00:00:19", "Dana"), ("00:01:08", "You"), ("00:01:16", "Priya"), ("00:02:11", "You"), ("00:03:05", "Omar")]
    assert out[1].task.startswith("update the budget spreadsheet")  # owner filled from the later mention


def test_similar_tasks_for_different_targets_or_people_are_not_merged():
    mk = lambda t, o=None, d=None, ts="00:00:01": ActionItem(task=t, owner=o, deadline_or_context=d, timestamp=ts)
    out = merge_action_items([mk("send the report to Alice", "Dana", "Friday"), mk("send the report to Bob", "Dana", "Friday")])
    assert len(out) == 2
    out = merge_action_items([mk("book the venue", "Omar"), mk("book the venue", "Priya")])
    assert len(out) == 2
    out = merge_action_items([mk("email the client"), mk("email the vendor")])
    assert len(out) == 2


def test_compound_is_kept_unless_every_half_is_its_own_task():
    mk = lambda t: ActionItem(task=t, timestamp="00:00:01")
    kept = merge_action_items([mk("email the client about the delay"), mk("update the budget spreadsheet and email the client")])
    assert len(kept) == 2  # "update the budget spreadsheet" is not a task of its own, so the compound stays
    dropped = merge_action_items([mk("email the client about the delay"), mk("update the budget spreadsheet"),
                                  mk("update the budget spreadsheet and email the client")])
    assert len(dropped) == 2


def test_final_order_follows_verified_timestamps_not_the_models_guesses():
    # Model says "00:00:01" for both; verify moves the later quote to its real segment. Order must follow that.
    segs = [Segment(timestamp="00:00:10", speaker_or_section="Remote", text="First we will paint the fence on Monday morning."),
            Segment(timestamp="00:05:00", speaker_or_section="Remote", text="Later someone must water the garden every evening.")]
    s = Session(source_type="live_meeting", title="t", segments=segs)

    def h(kind, user, n):
        if kind == "map":
            return map_json(action_items=[
                {"task": "water the garden", "timestamp": "00:00:01", "quote": "someone must water the garden every evening"},
                {"task": "paint the fence", "timestamp": "00:00:02", "quote": "we will paint the fence on Monday morning"}])
        return REDUCE_JSON
    out = analyze(s, FakeLLM(h)).action_items
    assert [(i.task, i.timestamp) for i in out] == [("paint the fence", "00:00:10"), ("water the garden", "00:05:00")]


def test_later_chunks_are_told_which_tasks_were_already_found():
    llm = FakeLLM()
    analyze(doc(30, text="filler " * 150 + QUOTE + "."), llm, target_tokens=600, overlap_tokens=100)
    map_prompts = [u for k, u in llm.calls if k == "map"]
    assert "Tasks already extracted" not in map_prompts[0]
    assert "Tasks already extracted" in map_prompts[1] and "Send the signed contract to legal (Dana)" in map_prompts[1]


# ---- empty answers, fallback reasons, and "I'll ..." spoken by You
def test_empty_but_valid_chunk_answer_is_not_a_failure():
    empty = json.dumps({"summary": "", "takeaways": [], "action_items": [], "open_questions_or_risks": []})
    calls = {"n": 0}

    def h(kind, user, n):
        if kind == "map":
            calls["n"] += 1
            return map_json() if calls["n"] == 1 else empty  # later chunks: nothing new
        return REDUCE_JSON
    llm = FakeLLM(h)
    r = analyze(doc(30, text="filler " * 150 + QUOTE + "."), llm, target_tokens=600, overlap_tokens=100)
    assert r.warnings == [] and llm.count("bullets") == 0 and len(r.action_items) == 1


def test_all_chunks_empty_gives_a_plain_no_content_result():
    empty = json.dumps({"summary": "", "takeaways": [], "action_items": [], "open_questions_or_risks": []})
    r = analyze(doc(2), FakeLLM(lambda k, u, n: empty))
    assert r.action_items == [] and "No substantive content" in r.executive_summary and r.warnings == []


def test_fallback_warning_says_why():
    llm = FakeLLM(lambda k, u, n: "- one\n- two" if k == "bullets" else "not json at all")
    r = analyze(doc(1), llm)
    assert any("no JSON object found" in w for w in r.warnings)


def test_object_with_none_of_our_keys_is_still_junk():
    with pytest.raises(ValueError):
        ChunkResult.model_validate({"foo": "bar"})


def test_you_saying_ill_owns_the_task_but_remote_and_non_commitments_do_not():
    s = Session(source_type="live_meeting", title="m", segments=[
        Segment(timestamp="00:00:10", speaker_or_section="You", text="Okay. I'll update the budget spreadsheet before Wednesday."),
        Segment(timestamp="00:00:20", speaker_or_section="Remote", text="Sure, I'll book the venue by the fifteenth."),
        Segment(timestamp="00:00:30", speaker_or_section="You", text="Someone should update the pricing page eventually.")])
    items = [ActionItem(task="update the budget spreadsheet", quote="I'll update the budget spreadsheet before Wednesday"),
             ActionItem(task="book the venue", quote="I'll book the venue by the fifteenth"),
             ActionItem(task="update pricing page", quote="Someone should update the pricing page eventually"),
             ActionItem(task="already owned", owner="Omar", quote="I'll update the budget spreadsheet before Wednesday")]
    out = verify_items(items, s)
    assert [i.owner for i in out] == ["You", None, None, "Omar"]
    doc_s = Session(source_type="document", title="d", segments=[Segment(timestamp="Page 1", speaker_or_section="You", text="I'll do it by Friday for sure.")])
    assert verify_items([ActionItem(task="do it", quote="I'll do it by Friday for sure")], doc_s)[0].owner is None


# ---- transcript quality: the real first Google Meet call (Whisper tiny.en looping on unclear audio)
REAL_CALL = [
    ("00:00:04", "Remote", "Let's take a look at the picture. of our business information. We're going to remember the restrictions. We'll be happy to thank you, everybody. Just..."),
    ("00:00:55", "Remote", "the branch of the line, set it, set it, set it."),
    ("00:00:55", "You", "Let me just say it. So. What is the name of the man? What is the name of the man? What is the name of the man?"),
    ("00:01:10", "Remote", "It's a good one. I'm a good one. I'm a good one."),
    ("00:01:27", "You", "We'll do this."),
    ("00:01:30", "Remote", "Thanks. and introduce two notes, a condition of working six to the moment. I hope you have a nice one. Yes, by adding six to 10 minutes and it's going to reach me before I take a question."),
    ("00:02:20", "Remote", "I'll see you next time."),
]


def _live(rows):
    return Session(source_type="live_meeting", title="call", segments=[Segment(timestamp=t, speaker_or_section=s, text=x) for t, s, x in rows])


def test_looping_transcript_gets_a_visible_warning():
    w = transcript_warnings(_live(REAL_CALL))
    assert len(w) == 1 and "3 of 7" in w[0] and "unreliable" in w[0]
    r = analyze(_live(REAL_CALL), FakeLLM())
    assert r.warnings and "repeated phrases" in r.warnings[0]


def test_normal_speech_and_emphasis_do_not_trigger_the_warning():
    assert loop_share("No, no, no, I really disagree with that plan.") == 0.0  # 3x one word is emphasis
    assert transcript_warnings(doc(3, source="live_meeting")) == []
    clean = [("00:00:01", "Remote", "We will ship on Monday and then review the numbers together on Tuesday morning."),
             ("00:00:09", "You", "Sounds good, I will send the notes after lunch."),
             ("00:00:15", "Remote", "Great, one more thing about the budget that we discussed last week.")]
    assert transcript_warnings(_live(clean)) == []


def test_one_odd_segment_is_not_enough_and_documents_are_exempt():
    rows = REAL_CALL[1:2] + [("00:00:%02d" % i, "Remote", "A perfectly ordinary sentence about the project schedule.") for i in range(10, 16)]
    assert transcript_warnings(_live(rows)) == []
    d = Session(source_type="document", title="d", segments=[Segment(timestamp="Page 1", speaker_or_section="A", text="n/a n/a n/a n/a n/a n/a n/a n/a")] * 4)
    assert transcript_warnings(d) == []


# ---- open questions: consolidated by the reduce step, capped when it cannot
def test_reduce_consolidates_open_questions_across_chunks():
    def h(kind, user, n):
        if kind == "map":
            return map_json(open_questions_or_risks=[f"Partner portal still slower than target (mention {n})", f"Unexplained spike number {n}"])
        return json.dumps({"executive_summary": "S", "key_takeaways": ["T"],
                           "open_questions_or_risks": ["Is the partner portal slowdown understood?", "Does legal have capacity?"]})
    llm = FakeLLM(h)
    r = analyze(doc(30, text="filler " * 150 + QUOTE + "."), llm, target_tokens=600, overlap_tokens=100)
    assert r.open_questions_or_risks == ["Is the partner portal slowdown understood?", "Does legal have capacity?"]
    reduce_prompt = next(u for k, u in llm.calls if k == "reduce")
    assert "\n? " in reduce_prompt  # the chunks' open questions reached the reduce step


def test_open_questions_are_capped_when_reduce_does_not_consolidate():
    n = {"i": 0}

    def h(kind, user, k):
        if kind == "map":
            n["i"] += 1
            qs = [f"Question about topic{n['i']}x{j} alpha{n['i']} beta{j}" for j in range(6)]
            return map_json(open_questions_or_risks=qs)
        return REDUCE_JSON  # no open_questions key
    r = analyze(doc(30, text="filler " * 150), FakeLLM(h), target_tokens=600, overlap_tokens=100)
    assert 0 < len(r.open_questions_or_risks) <= 8
