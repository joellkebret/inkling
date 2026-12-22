import pytest

from app.rules import WORDS, artist_score, guesser_score, ink_cost, levenshtein, normalize, remaining_seconds
from app.schemas import Draw, action_adapter
from pydantic import ValidationError


def stroke(**overrides):
    fields = {
        "type": "draw", "game_id": "game", "round_id": "round", "action_id": "action",
        "stroke_id": "stroke", "start": {"x": 0, "y": 0}, "end": {"x": 3, "y": 4},
        "color": "#123456", "width": 4,
    }
    return Draw.model_validate(fields | overrides)


def test_ink_costs():
    assert ink_cost(stroke(), 1) == 5
    assert ink_cost(stroke(width=24), 1) == 5
    assert ink_cost(stroke(type="erase"), 0.5) == 2.5
    assert ink_cost(stroke(type="erase", width=24), 0.5) == 2.5
    assert ink_cost(stroke(end={"x": 0, "y": 0}), 1) == 1


@pytest.mark.parametrize("seconds,points", [(90, 450), (60, 300), (30, 150), (10, 50)])
def test_guesser_scoring(seconds, points):
    assert guesser_score(seconds) == points
    assert remaining_seconds(100, 100 - seconds) == seconds


def test_artist_median_scoring():
    assert artist_score([], 3) == 0
    assert artist_score([90, 10, 60], 4) == 300
    assert artist_score([20, 21], 3) == 103
    assert remaining_seconds(100, 70.1) == 29


def test_two_player_artist_scoring():
    assert artist_score([90], 2) == 225
    assert artist_score([60], 2) == 150
    assert artist_score([1], 2) == 3
    assert artist_score([], 2) == 0


def test_normalization_and_distance():
    assert normalize("  APPLE ") == "apple"
    assert levenshtein("aple", "apple") == 1
    assert levenshtein("cat", "dog") == 3


def test_word_bank_has_300_distinct_words():
    assert len(WORDS) == len({normalize(word) for word in WORDS}) == 300


@pytest.mark.parametrize("overrides", [
    {"width": 25}, {"width": 0}, {"color": "red"}, {"start": {"x": -1, "y": 0}},
    {"end": {"x": 800.1, "y": 0}}, {"end": {"x": float("nan"), "y": 0}},
    {"ink": 10000},
])
def test_invalid_drawing(overrides):
    with pytest.raises(ValidationError):
        stroke(**overrides)


def test_invalid_action():
    with pytest.raises(ValidationError):
        action_adapter.validate_python({"type": "start_game", "score": 10})
