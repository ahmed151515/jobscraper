from jobscraper.hashing import matchable_text, normalize_text, post_hash, strip_urls
from jobscraper.filtering import match_keywords


def test_normalize_case_and_whitespace():
    assert normalize_text("  Hello   WORLD ") == "hello world"


def test_arabic_normalization():
    assert normalize_text("أَحْمَد") == "احمد"
    assert normalize_text("مدرسة") == "مدرسه"


def test_same_text_different_case_has_same_hash():
    assert post_hash("Backend Developer") == post_hash("  backend   developer  ")


def test_urls_are_removed_before_matching():
    text = "Apply at https://example.com/java-jobs now"
    assert "http" not in strip_urls(text)


def test_keyword_word_boundaries():
    matched, reason = match_keywords("JavaScript role", ["java"])
    assert not matched
    assert reason == "no include keyword matched"
    matched, reason = match_keywords("Java backend role", ["java"])
    assert matched
    assert "java" in reason


def test_keyword_phrase_and_arabic():
    matched, _ = match_keywords("We need a full stack engineer", ["full stack"])
    assert matched
    matched, _ = match_keywords("مطور باك اند", ["باك اند"])
    assert matched


def test_keyword_any_match_and_empty():
    assert match_keywords("laravel and php", ["python", "laravel"])[0]
    assert not match_keywords("anything", [])[0]
    assert matchable_text("Test") == "test"
