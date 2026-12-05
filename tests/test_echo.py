from buddy.analysis.echo import drop_echo, echo_warning
from buddy.core.schema import Segment, Session

# The real "cloud test" Google Meet call: the mic (You) also heard the remote voice.
ROWS = [
    ("00:00:00", "You", "Hi, Emily. Hi. Today we're going to talk about what computer science is. So I'm going to ask you a special question to see if you understand what you mean by"),
    ("00:00:04", "Remote", "Hi."),
    ("00:00:22", "You", "computer science, okay? So question number one, what is computer service or what is computer service that was"),
    ("00:00:25", "Remote", "Okay."),
    ("00:00:37", "You", "People often argue"),
    ("00:00:41", "Remote", "People often argue over whether computer science belongs in a science faculty or an engineering school."),
    ("00:00:45", "You", "of the way that on which the sounds belong in a science faculty of an engineering school. Here is why Confucius Science functions as an engineering discipline and practice."),
    ("00:00:55", "Remote", "Here is where computer science functions as an engineering discipline in practice. Engineering is the discipline application of formal theory"),
    ("00:01:01", "You", "Engineering is the disciplined application of formal, purely and empirical testing to build reliable, constrained systems that solve human problems."),
    ("00:01:05", "Remote", "and empirical testing to build reliable constrained systems that solve human problems"),
    ("00:01:13", "You", "When you design software, distributed databases or operating systems, we are not just proving"),
    ("00:01:14", "Remote", "when it is software distributed databases or operating systems We are not just proving theorems."),
    ("00:01:22", "You", "clearance, we are building artifacts that must run under strict limits of memory, latency"),
    ("00:01:23", "Remote", "We are building artifacts that must run under strict limits of memory, latency."),
    ("00:01:31", "You", "power and budget."),
    ("00:01:31", "Remote", "Power and budget."),
    ("00:01:47", "You", "Thank you."),
]


def live(rows):
    return Session(source_type="live_meeting", title="t", segments=[Segment(timestamp=t, speaker_or_section=s, text=x) for t, s, x in rows])


def test_real_call_echo_lines_are_removed_and_the_users_own_speech_is_kept():
    out, dropped = drop_echo(live(ROWS))
    assert [s.timestamp for s in dropped] == ["00:00:45", "00:01:01", "00:01:13", "00:01:22"]
    kept_you = [s.timestamp for s in out.segments if s.speaker_or_section == "You"]
    assert kept_you == ["00:00:00", "00:00:22", "00:00:37", "00:01:31", "00:01:47"]  # own words + short stubs stay
    assert sum(s.speaker_or_section == "Remote" for s in out.segments) == 8  # the clean loopback copy is never dropped


def test_confirming_what_remote_said_in_new_words_is_not_echo():
    rows = [("00:00:10", "Remote", "Dana will send the signed contract to legal by Friday."),
            ("00:00:18", "You", "Okay, so the lawyers get the paperwork before the weekend, and then what happens with the vendor?")]
    out, dropped = drop_echo(live(rows))
    assert dropped == [] and len(out.segments) == 2


def test_far_apart_in_time_or_other_speakers_or_documents_are_untouched():
    far = [("00:00:10", "Remote", "We are building artifacts that must run under strict limits of memory and latency."),
           ("00:05:00", "You", "We are building artifacts that must run under strict limits of memory and latency.")]
    assert drop_echo(live(far))[1] == []
    doc = Session(source_type="document", title="d", segments=[Segment(timestamp="Page 1", speaker_or_section="You", text="We are building artifacts that must run under strict limits of memory and latency.")] * 2)
    assert drop_echo(doc)[1] == []


def test_warning_names_the_count_and_examples_and_is_silent_when_nothing_was_dropped():
    _, dropped = drop_echo(live(ROWS))
    w = echo_warning(dropped)
    assert "4 microphone line(s)" in w and "[00:00:45]" in w and "transcript.jsonl is unchanged" in w
    assert echo_warning([]) is None


def test_echo_is_removed_in_the_report_but_the_saved_transcript_is_untouched(tmp_path):
    import pymupdf
    from fakes import REDUCE_JSON, FakeLLM, map_json
    from buddy.core.config import Settings
    from buddy.services.sessions import analyze_session
    from buddy.services.store import SessionStore

    store = SessionStore(tmp_path / "data")
    s = live(ROWS)
    store.create(s, status="stopped")
    before = store.transcript_path(s.session_id).read_text(encoding="utf-8")
    run = analyze_session("latest", cfg=Settings(_env_file=None, data_dir=tmp_path / "data"),
                          llm=FakeLLM(lambda k, u, n: map_json(action_items=[]) if k == "map" else REDUCE_JSON))
    assert store.transcript_path(s.session_id).read_text(encoding="utf-8") == before
    assert any("4 microphone line(s)" in w for w in run.result.warnings)
    text = "".join(p.get_text() for p in pymupdf.open(run.report_path))
    assert "Confucius" not in text and "Hi, Emily" in text


def test_a_first_person_commitment_is_never_dropped_even_if_it_resembles_remote_speech():
    rows = [("00:00:10", "Remote", "Dana will send the signed contract to legal by Friday afternoon."),
            ("00:00:12", "You", "I'll send the signed contract to legal by Friday afternoon.")]
    out, dropped = drop_echo(live(rows))
    assert dropped == [] and len(out.segments) == 2


def test_same_topic_replies_with_shared_vocabulary_are_not_echo():
    rows = [("00:00:10", "Remote", "The billing module looked steadier than last week and the support queue stayed quiet on Tuesday."),
            ("00:00:19", "You", "Interesting, the support queue was busier on my side, and the billing module surprised me on Monday.")]
    assert drop_echo(live(rows))[1] == []
