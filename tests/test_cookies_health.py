"""services/cookies_health.py -- same login test as yt-dlp's _has_auth_cookies."""

from services.cookies_health import is_logged_in, is_logged_in_text, youtube_cookie_names

FUTURE, PAST = 4102444800, 1000000000  # 2100, 2001


def _line(name, expires=FUTURE, domain=".youtube.com", httponly=False):
    prefix = "#HttpOnly_" if httponly else ""
    return f"{prefix}{domain}\tTRUE\t/\tTRUE\t{expires}\t{name}\tvalue"


def _file(*lines):
    return "# Netscape HTTP Cookie File\n" + "\n".join(lines) + "\n"


def test_login_info_and_sapisid_is_logged_in():
    assert is_logged_in_text(_file(_line("LOGIN_INFO", httponly=True), _line("SAPISID")))


def test_any_sid_cookie_variant_counts():
    assert is_logged_in_text(_file(_line("LOGIN_INFO"), _line("__Secure-3PAPISID")))


def test_rotated_file_without_login_info_is_not_logged_in():
    # YouTube clears LOGIN_INFO on rotation but leaves 3PAPISID behind.
    assert not is_logged_in_text(_file(_line("__Secure-3PAPISID"), _line("SAPISID")))


def test_expired_cookies_do_not_count():
    assert not is_logged_in_text(_file(_line("LOGIN_INFO", expires=PAST), _line("SAPISID")))


def test_session_cookie_counts():
    assert is_logged_in_text(_file(_line("LOGIN_INFO", expires=0), _line("SAPISID")))


def test_other_domains_are_ignored():
    assert not is_logged_in_text(_file(_line("LOGIN_INFO", domain=".google.com"), _line("SAPISID", domain=".google.com")))


def test_comments_and_junk_are_ignored():
    assert youtube_cookie_names("# comment\n\nnot a cookie line\n") == set()


def test_missing_file_is_not_logged_in(tmp_path):
    assert not is_logged_in(tmp_path / "nope.txt")


# --- per-site logins and filtering ------------------------------------------

from services.cookies_health import filter_text, sanitize_dir, site_logins  # noqa: E402


def test_site_logins_reports_each_site_present():
    text = _file(
        _line("LOGIN_INFO"), _line("SAPISID"),
        _line("sessionid", domain=".instagram.com"),
        _line("guest_id", domain=".x.com"),
    )
    assert site_logins(text) == {"youtube": True, "instagram": True, "x": False}


def test_x_login_counts_on_either_domain():
    assert site_logins(_file(_line("auth_token", domain=".twitter.com"))) == {"x": True}


def test_filter_keeps_only_the_supported_sites():
    text = _file(
        _line("LOGIN_INFO", httponly=True),
        _line("SID", domain=".google.com"),
        _line("sessionid", domain="www.instagram.com"),
        _line("auth_token", domain=".x.com"),
        _line("session", domain=".credit-agricole.fr"),
        _line("other", domain="transmission.platypod.ovh"),
        _line("evil", domain=".notyoutube.com"),
    )
    result = filter_text(text)
    assert (result.kept, result.dropped) == (4, 3)
    assert result.dropped_domains == ("credit-agricole.fr", "notyoutube.com", "platypod.ovh")
    assert "credit-agricole" not in result.text and "notyoutube" not in result.text
    assert result.text.startswith("# Netscape HTTP Cookie File")
    # What is kept is untouched, #HttpOnly_ prefix included.
    assert "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE" in result.text
    assert is_logged_in_text(result.text) is False  # LOGIN_INFO alone, no SAPISID


def test_filter_drops_malformed_data_lines():
    result = filter_text("# Netscape HTTP Cookie File\nnot a cookie line\n")
    assert (result.kept, result.dropped) == (0, 1)


def test_sanitize_dir_rewrites_only_files_with_other_sites_and_keeps_mtime(tmp_path):
    clean = tmp_path / "clean.txt"
    clean.write_text(_file(_line("LOGIN_INFO"), _line("SAPISID")))
    dirty = tmp_path / "dirty.txt"
    dirty.write_text(_file(_line("LOGIN_INFO"), _line("session", domain=".bank.example")))
    import os
    os.utime(dirty, (1_700_000_000, 1_700_000_000))

    assert sanitize_dir(tmp_path) == {"dirty": 1}
    assert "bank.example" not in dirty.read_text()
    assert dirty.stat().st_mtime == 1_700_000_000
    assert sanitize_dir(tmp_path) == {}  # idempotent


def test_sanitize_dir_without_the_directory_is_a_noop(tmp_path):
    assert sanitize_dir(tmp_path / "missing") == {}


# --- write_back -----------------------------------------------------------------

from services.cookies_health import write_back  # noqa: E402

LOGIN_FILE = _file(_line("LOGIN_INFO"), _line("SAPISID"))


def test_write_back_saves_a_refreshed_login_and_filters_it(tmp_path):
    path = tmp_path / "o.txt"
    path.write_text(LOGIN_FILE)
    refreshed = LOGIN_FILE + _line("PSIDTS") + "\n" + _line("x", domain=".bank.example") + "\n"
    assert write_back(path, refreshed, LOGIN_FILE) == "written"
    assert "PSIDTS" in path.read_text() and "bank.example" not in path.read_text()


def test_write_back_never_replaces_a_login_with_a_rotated_jar(tmp_path):
    path = tmp_path / "o.txt"
    path.write_text(LOGIN_FILE)
    assert write_back(path, _file(_line("SAPISID")), LOGIN_FILE) == "not_logged_in"
    assert path.read_text() == LOGIN_FILE


def test_write_back_skips_an_identical_jar(tmp_path):
    path = tmp_path / "o.txt"
    path.write_text(LOGIN_FILE)
    assert write_back(path, LOGIN_FILE, LOGIN_FILE) == "unchanged"


def test_write_back_leaves_a_file_that_changed_meanwhile(tmp_path):
    path = tmp_path / "o.txt"
    path.write_text(LOGIN_FILE + _line("NEW") + "\n")
    assert write_back(path, LOGIN_FILE + _line("PSIDTS") + "\n", LOGIN_FILE) == "changed_meanwhile"
    assert "PSIDTS" not in path.read_text()


# --- merge_text -------------------------------------------------------------------

from services.cookies_health import merge_text  # noqa: E402


def test_merge_replaces_only_the_sites_the_upload_covers():
    existing = _file(
        _line("LOGIN_INFO", domain=".youtube.com"), _line("OLD", domain=".google.com"),
        _line("auth_token", domain=".x.com"),
    )
    uploaded = _file(_line("LOGIN_INFO", domain=".youtube.com"), _line("SAPISID", domain=".youtube.com"))
    merged = merge_text(existing, uploaded)
    # YouTube replaced (its google.com companion too), X kept.
    assert "OLD" not in merged and "auth_token" in merged and "SAPISID" in merged
    assert merged.startswith("# Netscape HTTP Cookie File")


def test_merge_of_another_site_keeps_youtube():
    existing = _file(_line("LOGIN_INFO"), _line("SAPISID"))
    merged = merge_text(existing, _file(_line("sessionid", domain=".instagram.com")))
    assert is_logged_in_text(merged) and "sessionid" in merged


def test_merge_drops_unsupported_sites_from_both_sides():
    existing = _file(_line("LOGIN_INFO"), _line("old", domain=".bank.example"))
    merged = merge_text(existing, _file(_line("new", domain=".bank.example")))
    assert "bank.example" not in merged and "LOGIN_INFO" in merged
