"""Every phrase in the active codebook must classify to its own group."""

import json

from pekingclaw.codebook import AMBIGUOUS, NONE, Codebook


def test_all_phrases_classify_correctly():
    cb, path = Codebook.load()
    data = json.loads(path.read_text(encoding="utf-8"))
    for kind in ("left", "right", "celebrate", "sad"):
        for phrase in data[kind]["phrases"]:
            assert cb.classify(phrase).kind == kind, (kind, phrase)


def test_small_talk_does_not_move():
    cb, _ = Codebook.load()
    for t in ["Hello robot!", "What is your name?", "Are you ready?", "Can you see my hands?"]:
        assert cb.classify(t).kind == NONE, t


def test_mixed_signals_are_ambiguous():
    cb = Codebook({"left": {"keywords": ["aaa"]}, "right": {"keywords": ["bbb"]}})
    assert cb.classify("aaa bbb").kind == AMBIGUOUS
