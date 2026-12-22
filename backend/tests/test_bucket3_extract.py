"""Tests for services/bucket3_extract.py against sanitized fixtures shaped
after real Backpack Capture exports (see that module's docstring - every
regex here was validated against a real capture before being committed).
No real student data in any fixture."""
import os
from datetime import UTC, datetime

from services import bucket3_extract as ex

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "bucket3")


def _load(name: str) -> str:
    with open(os.path.join(FIXTURES_DIR, name), encoding="utf-8") as f:
        return f.read()


def test_classify_page_recognizes_known_shapes():
    assert ex.classify_page("classroom", "https://classroom.google.com/u/2/w/ABC123/t/all").pattern == (
        "classroom:/u/N/w/:courseId/t/all"
    )
    assert ex.classify_page("classroom", "https://classroom.google.com/u/2/c/ABC123").pattern == "classroom:/u/N/c/:courseId"
    assert ex.classify_page("classroom", "https://classroom.google.com/u/2/h/st").pattern == "classroom:/u/N/h"
    assert (
        ex.classify_page("genesis", "https://parents.example.org/genesis/parents?tab2=studentsummary&studentid=1").pattern
        == "genesis:studentsummary"
    )
    # The extension crawls down to each item's own detail page, so these
    # arrive routinely and are named rather than left "unrecognized".
    assert ex.classify_page("classroom", "https://classroom.google.com/u/0/c/AAA/a/BBB/details").pattern == (
        "classroom:/u/N/c/:courseId/a/:id/details"
    )
    assert ex.classify_page("classroom", "https://classroom.google.com/u/0/c/AAA/m/DDD/details").pattern == (
        "classroom:/u/N/c/:courseId/m/:id/details"
    )
    assert ex.classify_page("classroom", "https://classroom.google.com/u/2/weird").pattern == "classroom:other"


def test_extract_course_map_reads_both_slug_and_numeric_id():
    text = _load("classroom_classwork.txt")
    cm = ex.extract_course_map(text)
    assert cm.by_slug["AAAASLUG"] == "ALGEBRA I"
    assert cm.by_numeric["111111111"] == "ALGEBRA I"
    assert cm.by_slug["BBBBSLUG"] == "ENGLISH 9"


def test_extract_classroom_account_reads_the_embedded_newline_email():
    text = _load("classroom_classwork.txt")
    result = ex.extract_classroom_account(text)
    assert result == ("Sample Student", "9999999@chclc.org")


def test_classroom_account_student_id_extracts_numeric_local_part():
    text = _load("classroom_classwork.txt")
    assert ex.classroom_account_student_id(text) == "9999999"


def test_classroom_account_student_id_returns_none_for_non_numeric_login():
    text = "[aria-label] Google Account: Jane Doe  \n(jane.doe@example.org) (role=button)"
    assert ex.classroom_account_student_id(text) is None


def test_extract_classroom_work_items_combines_both_shapes():
    text = _load("classroom_classwork.txt")
    cm = ex.extract_course_map(text)
    items = {i.external_uid: i for i in ex.extract_classroom_work_items("https://classroom.google.com/u/2/w/AAAASLUG/t/all", text, cm)}

    assert items["si:900001"].title == "Reading Response 1"
    assert items["si:900001"].course_name == "ALGEBRA I"
    assert items["si:900001"].due_raw is None

    assert items["si:900002"].title == "Chapter Quiz"
    assert items["si:900002"].due_raw == "Sep 16, 9:30 AM"
    assert items["si:900002"].item_type == "assignment"

    assert items["si:900003"].title == "Vocab Sheet"
    assert items["si:900003"].due_raw == "Tomorrow"
    assert items["si:900003"].course_name == "ENGLISH 9"


def test_button_without_a_type_line_is_not_treated_as_a_work_item():
    text = _load("classroom_classwork.txt")
    cm = ex.extract_course_map(text)
    items = ex.extract_classroom_work_items("https://classroom.google.com/u/2/w/AAAASLUG/t/all", text, cm)
    titles = {i.title for i in items}
    assert "Lunch Period" not in titles


def test_extract_genesis_identity():
    text = _load("genesis_daily_view.txt")
    identity = ex.extract_genesis_identity(text)
    assert identity.first_name == "Sample"
    assert identity.last_name == "Student"
    assert identity.student_id == "9999999"
    assert identity.school == "Cherry Hill High School East"


def test_extract_genesis_cycle():
    assert ex.extract_genesis_cycle(_load("genesis_daily_view.txt")) == "1"


def test_extract_genesis_daily_blocks_handles_lunch_with_no_teacher():
    date_, blocks = ex.extract_genesis_daily_blocks(_load("genesis_daily_view.txt"))
    assert date_ == "09/14"
    by_period = {b.period: b for b in blocks}
    assert by_period["A"].course == "GEOMETRY A"
    assert by_period["A"].teacher == "Lee/Park"
    assert by_period["A"].time_start == "7:30 AM"
    assert by_period["A"].time_end == "8:27 AM"
    assert by_period["A"].room == "C203"
    assert by_period["A"].term == "FY"
    # Lunch has no teacher line in real Genesis markup - must not shift
    # the room into the teacher field or vice versa.
    assert by_period["L2"].teacher is None
    assert by_period["L2"].room == "CAF"


def test_extract_genesis_list_blocks():
    blocks = ex.extract_genesis_list_blocks(_load("genesis_list_view.txt"))
    by_period = {b.period: b for b in blocks}
    assert by_period["A"].course == "GEOMETRY A"
    assert by_period["A"].term == "FY"
    assert by_period["A"].teacher == "Lee/Park"
    assert by_period["A"].room == "C203"
    assert by_period["A"].days == "123456"


def test_extract_genesis_list_blocks_returns_none_on_daily_view_text():
    assert ex.extract_genesis_list_blocks(_load("genesis_daily_view.txt")) is None


def test_resolve_due_date_relative_words():
    anchor = datetime(2026, 9, 14, 12, 0, tzinfo=UTC)  # a Monday
    assert ex.resolve_due_date("Tomorrow", anchor) == "2026-09-15"
    assert ex.resolve_due_date("Today", anchor) == "2026-09-14"
    assert ex.resolve_due_date(None, anchor) is None


def test_resolve_due_date_weekday_name_finds_next_occurrence():
    anchor = datetime(2026, 9, 14, 12, 0, tzinfo=UTC)  # Monday
    assert ex.resolve_due_date("Friday", anchor) == "2026-09-18"


def test_resolve_due_date_bare_month_day_is_the_capture_calendar_year():
    anchor = datetime(2026, 10, 23, 20, 10, tzinfo=UTC)
    assert ex.resolve_due_date("Oct 27", anchor) == "2026-10-27"
    # Classroom leaves the year off anything in the current calendar year,
    # so a bare spring date seen in October is last spring - real posts from
    # one capture, which a school-year guess had put in 2027.
    assert ex.resolve_due_date("Jan 20, 11:59 PM", anchor) == "2026-01-20"
    assert ex.resolve_due_date("May 29, 12:30 PM", anchor) == "2026-05-29"
    # The calendar year of the family's local day, not UTC's.
    new_years_eve = datetime(2027, 1, 1, 3, 0, tzinfo=UTC)  # 10pm Dec 31 in NJ
    assert ex.resolve_due_date("Dec 31", new_years_eve) == "2026-12-31"
    assert ex.resolve_due_date("Feb 30", anchor) is None


def test_resolve_due_date_prefers_an_explicit_year_over_inference():
    anchor = datetime(2026, 9, 14, 12, 0, tzinfo=UTC)
    # Classroom prints the year on a date outside the current calendar
    # year. Inferring one instead re-dated last year's work into the current
    # school year, so it came back as current (and, once late policies
    # existed, as still worth credit).
    assert ex.resolve_due_date("Sep 4, 2025, 11:30 AM", anchor) == "2025-09-04"
    assert ex.resolve_due_date("Due Sep 4, 2025", anchor) == "2025-09-04"
    # A clock time following the day is not a year.
    assert ex.resolve_due_date("Sep 16, 9:30 AM", anchor) == "2026-09-16"
    assert ex.resolve_due_date("Fri, Sep 18, 11:59 PM", anchor) == "2026-09-18"
    assert ex.resolve_due_date("Jan 8, 2027", anchor) == "2027-01-08"


def test_course_codes_from_name_excludes_academic_year_ranges():
    codes = ex.course_codes_from_name("INTERMEDIATE GERMAN I H FY Period G 2026-27 682A-2, 682-2")
    assert ("682", "2") in codes
    assert ("2026", "27") not in codes


def test_course_codes_from_name_finds_trailing_code():
    assert ex.course_codes_from_name("F: CHEM-1A 331-10") == [("331", "10")]


def test_genesis_course_code_from_url():
    url = "https://parents.example.org/genesis/parents?tab2=gradebook&tab3=coursesummary&studentid=1&courseCode=331&courseSection=10"
    assert ex.genesis_course_code_from_url(url) == ("331", "10")
    assert ex.genesis_course_code_from_url("https://parents.example.org/genesis/parents") is None


def test_genesis_student_id_from_url_works_even_without_the_identity_block():
    # Gradebook pages have no page-body identity block (confirmed real:
    # they have "Grade:" from an assignment score but no "Student ID:")
    # so the URL param is the only universal identity signal.
    url = "https://parents.example.org/genesis/parents?tab2=gradebook&studentid=9999999"
    assert ex.genesis_student_id_from_url(url) == "9999999"


def test_normalize_title_is_case_and_punctuation_insensitive():
    assert ex.normalize_title('"Course Syllabus"') == ex.normalize_title("Course syllabus")
    assert ex.normalize_title("Reading Quiz (Informational Texts)") != ex.normalize_title(
        "Reading Quiz (Syllabus + Pros and Cons)"
    )


def test_classify_page_recognizes_gradebook_pages():
    course_url = "https://parents.example.org/genesis/parents?tab2=gradebook&tab3=coursesummary&studentid=1"
    weekly_url = "https://parents.example.org/genesis/parents?tab2=gradebook&tab3=weeklysummary&studentid=1"
    assert ex.classify_page("genesis", course_url).pattern == "genesis:gradebook-course"
    assert ex.classify_page("genesis", weekly_url).pattern == "genesis:gradebook-weekly"


def test_extract_genesis_course_grades_handles_description_weight_and_exempt():
    sheet = ex.extract_genesis_course_grades(_load("genesis_course_grades.txt"))
    assert sheet.marking_period == "MP1"
    assert sheet.marking_period_grade_pct == 80.0
    assert sheet.last_grade_posted == "9/10/26"
    by_title = {e.title: e for e in sheet.entries}

    reading = by_title["Reading Quiz"]
    assert reading.description == "Chapters 1-3"
    assert reading.category == "Minor Assessments"
    assert reading.score_earned == 8.0 and reading.score_possible == 10.0 and reading.percent == 80.0

    essay = by_title["Essay Draft"]
    assert essay.description is None  # no description line for this entry
    assert essay.updated is True

    syllabus = by_title["Course Syllabus"]
    assert syllabus.status == "Exempt"
    assert syllabus.score_earned is None
    assert syllabus.score_possible == 5.0  # from "Assignment Pts: 5"

    vocab = by_title["Vocab Worksheet"]
    assert vocab.score_earned == 0.0 and vocab.score_possible == 10.0


def test_extract_genesis_course_grades_handles_no_assignments():
    sheet = ex.extract_genesis_course_grades(_load("genesis_course_grades_empty.txt"))
    assert sheet.entries == []
    assert sheet.marking_period_grade_pct == 0.0


LIST_URL = (
    "https://parents.example.org/genesis/parents?tab1=studentdata&tab2=gradebook&tab3=listassignments"
    "&studentid=1&action=form&date=11/10/2026"
)


def test_extract_genesis_list_assignments_reads_every_card_graded_or_not():
    assert ex.classify_page("genesis", LIST_URL + "&dateRange=MP1").pattern == "genesis:gradebook-list"
    page = ex.extract_genesis_list_assignments(_load("genesis_list_assignments.txt"))
    assert page.complete
    assert page.courses == {"ENGLISH 10": ("121", "1"), "CHEMISTRY 1A": ("331", "10"), "PHYS ED 10": ("3002", "5")}
    by_title = {a.entry.title: a for a in page.assignments}
    assert list(by_title) == ["Essay Revisions", "Periodic Table Quiz", "Exit Ticket", "Density Lab", "Reading Check"]
    assert {(a.course, a.marking_period) for a in page.assignments} == {("ENGLISH 10", "MP1"), ("CHEMISTRY 1A", "MP1")}

    # "No Grade": listed, nothing graded yet. The teacher's comment isn't kept.
    essay = by_title["Essay Revisions"].entry
    assert (essay.weekday_date, essay.category, essay.description) == ("Mon 11/9", "Minor Assessments", None)
    assert essay.score_possible == 5.0 and not ex.is_graded(essay)

    quiz = by_title["Periodic Table Quiz"].entry
    assert quiz.description == "Sign in sheet for the review session is on the board."
    assert quiz.category == "Major Assessments"
    assert (quiz.score_earned, quiz.score_possible, quiz.percent) == (13.0, 45.0, 28.9)

    ticket = by_title["Exit Ticket"].entry
    assert ticket.updated and ticket.status is None and ticket.percent == 80.0

    lab = by_title["Density Lab"].entry
    assert (lab.status, lab.score_possible) == ("Missing", 25.0) and ex.is_graded(lab)
    assert by_title["Reading Check"].entry.status == "Absent"


def test_a_list_read_short_of_its_table_is_incomplete():
    text = _load("genesis_list_assignments.txt")
    page = ex.extract_genesis_list_assignments(text[: text.rindex("Reading Check\nClose")])
    assert len(page.assignments) == 4 and not page.complete
    # Before Backpack Capture 0.10.0 the class dropdown's codes weren't in the text.
    page = ex.extract_genesis_list_assignments(text.replace(" (value: 331:10)", ""))
    assert "CHEMISTRY 1A" not in page.courses and len(page.assignments) == 5
    assert ex.extract_genesis_list_assignments(_load("genesis_course_grades.txt")) is None


def test_genesis_list_range_is_only_a_whole_range():
    assert ex.genesis_list_range(LIST_URL + "&dateRange=MP1&courseAndSection=&status=") == "MP1"
    assert ex.genesis_list_range(LIST_URL + "&dateRange=MP2") == "MP2"
    assert ex.genesis_list_range(LIST_URL + "&dateRange=MP1&courseAndSection=121:1&status=") is None
    assert ex.genesis_list_range(LIST_URL + "&dateRange=MP1&courseAndSection=&status=GRADED") is None
    assert ex.genesis_list_range(LIST_URL) is None


def test_extract_genesis_marking_periods_resolves_school_year_and_dedups_repeats():
    anchor = datetime(2026, 9, 14, 12, 0, tzinfo=UTC)
    mps = ex.extract_genesis_marking_periods(_load("genesis_weekly_summary.txt"), anchor)
    assert [mp.label for mp in mps] == ["MP1", "MP2", "MP3", "MP4"]
    by_label = {mp.label: mp for mp in mps}
    assert by_label["MP1"].start_date == "2026-09-02"
    assert by_label["MP1"].end_date == "2026-11-10"
    # MP2 crosses the calendar year boundary (Nov -> Jan).
    assert by_label["MP2"].start_date == "2026-11-11"
    assert by_label["MP2"].end_date == "2027-01-27"
    assert by_label["MP3"].start_date == "2027-01-28"
    assert by_label["MP4"].end_date == "2027-06-17"


FEED_URL = "https://classroom.google.com/u/2/w/AAAASLUG/t/all"


def _feed_items():
    text = _load("classroom_stream_feed.txt")
    cm = ex.extract_course_map(text)
    return text, cm, {i.external_uid: i for i in ex.extract_classroom_work_items(FEED_URL, text, cm)}


def test_feed_card_and_grid_row_merge_into_one_item_with_teacher_posted_and_status():
    _text, _cm, items = _feed_items()
    pre = items["si:900010"]
    assert pre.title == "Pre-Test Form"
    assert pre.teacher_name == "Pat Jones"
    assert pre.posted_raw == "Sep 11"
    assert pre.status == "Graded"  # card shows both "Completed" and "Graded"; the specific one wins
    assert pre.due_raw == "Sep 12"  # only the grid row has it
    assert not any(uid.startswith("hash:") for uid in items)


def test_only_the_pages_own_classwork_rows_read_status():
    _text, _cm, items = _feed_items()
    assert items["si:900010"].status_read  # a grid row, merged with its feed card
    assert items["si:900030"].status_read and items["si:900030"].status is None  # a row with no label: not finished
    stream = ex.extract_classroom_work_items("https://classroom.google.com/u/2/c/AAAASLUG", _text, _cm)
    assert not any(i.status_read for i in stream)  # same rows, but not on a Classwork tab


def test_two_line_button_label_is_rejoined():
    _text, _cm, items = _feed_items()
    lab = items["si:900030"]
    assert lab.title.startswith("Lab Safety Contract")
    assert lab.due_raw == "Fri, Sep 18, 11:59 PM"
    assert lab.status is None


def test_rows_take_their_course_from_the_enclosing_view_not_a_stale_url():
    # Real shape: Classroom kept English's view (opened just before) in the
    # DOM of a capture taken under Geometry's Classwork URL.
    text = "\n".join(
        [
            "[aria-label] GEOM A Per A 2026-27 210-1 (role=menuitem) (href: /u/2/c/ODAwMDAwMDAwMDAy) (data-id: 800000000002)",
            "[aria-label] ENG 2A Block B (26-27) 121-1 (role=menuitem) (href: /u/2/c/ODAwMDAwMDAwMDAz) (data-id: 800000000003)",
            "Classwork for GEOM A Per A 2026-27 210-1 - Classroom",
            "[aria-label] Loading (role=status)",
            '(data-p: %.@."ODAwMDAwMDAwMDAz"]) (data-node-index: 0;0) (data-view-id: ucc-58)',
            "(data-include-stream-item-materials: true) (data-draggable-item-id: 800000000005) (data-stream-item-id: 800000000005)",
            "[aria-label] Part One of F451 + Study Guide (DUE) (role=button)",
            "Assignment",
            "assignment",
            "(data-type: 2) (data-visibility: 2) (data-stream-item-id: 800000000005)",
            "Due Sep 23",
        ]
    )
    cm = ex.extract_course_map(text)
    assert cm.by_code[("121", "1")] == "ENG 2A Block B (26-27) 121-1"
    assert ex.course_codes_from_name("ENG 2A Block B (26-27) 121-1") == [("121", "1")]
    [item] = ex.extract_classroom_work_items("https://classroom.google.com/u/2/w/ODAwMDAwMDAwMDAy/t/all", text, cm)
    assert item.course_id == "ODAwMDAwMDAwMDAz"
    assert item.course_name == "ENG 2A Block B (26-27) 121-1"
    assert not item.status_read  # a leftover view can be hours old


def test_stream_id_is_decoded_from_the_item_link():
    assert ex._stream_id_from_href("/u/2/c/X/a/ODAwMDAwMDAwMDA4/details") == "800000000008"
    assert ex._stream_id_from_href("/u/2/c/X/a/ITEM1/details") is None
    assert ex._stream_id_from_href(None) is None


def test_extract_classroom_announcements():
    text, cm, _items = _feed_items()
    [a] = ex.extract_classroom_announcements(FEED_URL, text, cm)
    assert a.external_uid == "si:900020"
    assert a.item_type == "announcement"
    assert a.teacher_name == "Pat Jones"
    assert a.posted_raw == "Sep 3"
    assert a.title == "Bring your Chromebook"
    assert a.body == "Dear Students,\nBring your Chromebook to class every day next week."
    assert a.course_name == "ALGEBRA I 101-1"


def test_resolve_due_date_handles_weekday_prefixes_times_and_local_date():
    anchor = datetime(2026, 9, 14, 12, 0, tzinfo=UTC)  # Monday
    assert ex.resolve_due_date("Fri, Sep 18, 11:59 PM", anchor) == "2026-09-18"
    assert ex.resolve_due_date("Friday, 11:59 PM", anchor) == "2026-09-18"
    assert ex.resolve_due_date("7:30 AM", anchor) == "2026-09-14"
    assert ex.resolve_due_date("Due Sep 16", anchor) == "2026-09-16"
    assert ex.resolve_due_date("Today, 10:30 AM", anchor) == "2026-09-14"
    # 01:52 UTC on Sep 14 is still Sep 13 in New York - "Tomorrow" means the 14th.
    late_evening = datetime(2026, 9, 14, 1, 52, tzinfo=UTC)
    assert ex.resolve_due_date("Tomorrow", late_evening) == "2026-09-14"


def test_resolve_posted_date_is_never_in_the_future():
    anchor = datetime(2026, 9, 14, 12, 0, tzinfo=UTC)
    assert ex.resolve_posted_date("Sep 11", anchor) == "2026-09-11"
    assert ex.resolve_posted_date("10:12 AM", anchor) == "2026-09-14"
    assert ex.resolve_posted_date("Yesterday", anchor) == "2026-09-13"
    january = datetime(2027, 1, 5, 15, 0, tzinfo=UTC)
    assert ex.resolve_posted_date("Dec 20", january) == "2026-12-20"
    assert ex.resolve_posted_date(None, anchor) is None


# Shapes below are trimmed, redacted reconstructions of real detail-page
# captures already sitting in production (bucket3_captures rows with
# adapter="classroom" and source_url matching .../a/<id>/details) -
# confirmed real, not guessed: an ungraded assignment reads
# "<teacher>\n•\n<posted>\n<N> points\n|\nDue <due>", a graded one reads
# "...\n<earned>\n/<possible>\n<earned> points out of possible <possible>\n|\nDue <due>",
# and some assignments carry no points line at all.
_DETAIL_UNGRADED_WITH_DUE = (
    "(role=main)\n(data-stream-item-id: 775191631526)\nassignment\nClass of 2029 OFFICER INTEREST MEETING\n"
    "(data-hide-copy-link: false) (data-stream-item-id: 775191631526)\n"
    "Holly Sassinsky\n•\nSep 1, 2025\n100 points\n|\nDue Sep 4, 2025, 11:30 AM\n"
    "(data-type: 2) (data-visibility: 2)\nYour work\n"
)
_DETAIL_UNGRADED_NO_DUE = (
    "(role=main)\n(data-stream-item-id: 555000111)\nassignment\nClass Officer Speech\n"
    "Anne Smith\n•\nApr 29\n100 points\n(data-type: 2) (data-visibility: 2)\n"
)
_DETAIL_GRADED = (
    "(role=main)\n(data-stream-item-id: 999888777)\nassignment\nWorksheet 4.2\n"
    "Kevin Smith\n•\nSep 8\n10\n/10\n10 points out of possible 10\n|\nDue Sep 8\n"
    "(data-type: 2) (data-visibility: 2)\n"
)
_DETAIL_NO_POINTS_LINE = (
    "(role=main)\n(data-stream-item-id: 111222333)\nassignment\nField Trip Permission Slip\n"
    "Jane Doe\n•\nOct 10\nDue Oct 20, 2025\n(data-type: 2) (data-visibility: 2)\n"
)
_DETAIL_NOT_A_DETAIL_PAGE = "Classwork - 4th Period English\n[aria-label] Assignment: Chapter 4, due Tomorrow\n"


def test_extract_classroom_detail_points_ungraded_with_and_without_due():
    assert ex.extract_classroom_detail_points(_DETAIL_UNGRADED_WITH_DUE) == ("775191631526", 100.0)
    assert ex.extract_classroom_detail_points(_DETAIL_UNGRADED_NO_DUE) == ("555000111", 100.0)


def test_extract_classroom_detail_points_graded_keeps_only_possible():
    # Real credit lives in Genesis's ChildGradeEntry - this only ever
    # records the possible side, never a second, possibly-disagreeing
    # "earned" figure.
    assert ex.extract_classroom_detail_points(_DETAIL_GRADED) == ("999888777", 10.0)


def test_extract_classroom_detail_points_no_points_line_is_not_zero():
    # None must mean "nothing to say", not "worth 0 points" - some real
    # assignments (permission slips, sign-ups) genuinely carry no points.
    assert ex.extract_classroom_detail_points(_DETAIL_NO_POINTS_LINE) == ("111222333", None)


# The page's shape as captured in 2026-12, with invented text: the class-comment
# line, what the teacher wrote, then the block of attachments.
_DETAIL_BLOCK = (
    "(data-is-edit-mode: false) (data-filter: 0) (data-addon-attachment-version-filter: 1) (data-material-parent-id: ab1c2d)\n"
    "(data-attachment-id: 900001)\n"
    "[aria-label] Attachment: Google Docs: Bridge rubric (title: Bridge rubric) (href: https://docs.google.com/document/d/x/edit) (data-focus-id: a-1)\n"
    "Bridge rubric\nGoogle Docs\n"
    "(data-attachment-id: 900002)\n"
    "[aria-label] Attachment: Link to https://example.org/bridges (title: Bridge gallery) (href: https://example.org/bridges) (data-focus-id: a-2)\n"
    "Bridge gallery\nhttps://example.org/bridges\n"
    "(data-mode: 7) (data-material-parent-id: ab1c2d)\n"
    "(data-type: 2) (data-visibility: 2)\nNo class comments\nClass comments\nYour work\n"
    "[aria-label] Attachment: PDF: Handed in by the student (title: Mine) (data-focus-id: a-3)\n"
)
_DETAIL_COMMENTS = (
    "(data-type: 2) (data-visibility: 2) (data-with-icon: true)\n(data-is-touch-wrapper: true)\n(data-idom-class: abc)\nAdd class comment\n"
)
_DETAIL_HEAD = "(role=main)\n(data-stream-item-id: 900777)\nassignment\nBridge model\nPat Jones\n•\nDec 1\n(Edited Dec 2)\n20 points\n|\nDue Dec 9, 9:30 AM\n"


def test_extract_classroom_detail_content_reads_the_instructions_and_what_is_attached():
    wrote = "Build a bridge from 40 sticks.\nIt must hold 2 pounds.\n1 point\nDue at the start of class.\n"
    content = ex.extract_classroom_detail_content(_DETAIL_HEAD + _DETAIL_COMMENTS + wrote + _DETAIL_BLOCK)
    # Lines that look like the header are the teacher's once past it, and what
    # the student attached to their own work is not the assignment's.
    assert content == ex.DetailContent("900777", wrote.strip(), ["Google Docs: Bridge rubric", "Link: Bridge gallery"])


def test_extract_classroom_detail_content_of_a_material_has_no_class_comment_line():
    page = "(data-stream-item-id: 900778)\nPat Jones\n•\nNov 17\n(Edited Nov 19)\nBring your binder.\n" + _DETAIL_BLOCK
    content = ex.extract_classroom_detail_content(page)
    assert content and content.instructions == "Bring your binder."


def test_extract_classroom_detail_content_tells_none_written_from_not_loaded():
    content = ex.extract_classroom_detail_content(_DETAIL_HEAD + _DETAIL_COMMENTS + _DETAIL_BLOCK)
    assert content and content.instructions is None
    assert ex.extract_classroom_detail_content(_DETAIL_HEAD + _DETAIL_COMMENTS + "Build a br") is None
    assert ex.extract_classroom_detail_content("(role=main)\nnothing here\n") is None


def test_extract_classroom_detail_points_returns_none_off_a_non_detail_page():
    assert ex.extract_classroom_detail_points(_DETAIL_NOT_A_DETAIL_PAGE) is None
