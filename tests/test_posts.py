from pathlib import Path

import pytest

from adi.report import _posts_note, find_posts

POSTS = Path(__file__).parent.parent / "posts"


def _post(title, date):
    return f'<title>{title}</title><time datetime="{date}">'


def test_posts_are_listed_newest_first(tmp_path):
    (tmp_path / "a.html").write_text(_post("Older", "2026-12-01"))
    (tmp_path / "b.html").write_text(_post("Newer", "2026-12-22"))
    posts = find_posts(tmp_path)
    assert [p["title"] for p in posts] == ["Newer", "Older"]
    note = _posts_note(posts)
    assert 'href="posts/b.html"' in note and note.index("Newer") < note.index("Older")


def test_a_report_without_posts_shows_no_link():
    assert _posts_note([]) == ""


def test_a_post_without_a_date_is_refused(tmp_path):
    (tmp_path / "a.html").write_text("<title>No date</title>")
    with pytest.raises(ValueError, match="a.html"):
        find_posts(tmp_path)


def test_every_published_post_can_be_listed():
    assert find_posts(POSTS)
