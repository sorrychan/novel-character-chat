from charbot.chat.guard import check_no_latin, latin_words


def test_plain_reply_with_gesture_passes() -> None:
    assert check_no_latin("(흘끗 돌아보다가 고개를 홱 돌린다.)\n\n얘, 너 울타리도 못 엮니?") is None


def test_self_review_in_english_is_caught_with_a_reason() -> None:
    reply = "울타리 엮는 것도 몰라?\n\nWait—I should not invent facts. Keep it short."

    reason = check_no_latin(reply)

    assert reason is not None and "Wait" in reason


def test_a_single_latin_letter_or_a_short_label_is_caught() -> None:
    assert latin_words("이건 A급이야") == ["A"]
    assert latin_words("얘, 그것도 모르니?\n\nAsk: 나는 울타리 엮기를 좀 아는 편이다.") == ["Ask"]


def test_digits_punctuation_and_markdown_stars_are_not_latin() -> None:
    assert check_no_latin("*(고개를 돌린다)* 열일곱이야. 3월에 왔니? …흥!") is None


def test_telling_the_truth_about_being_an_ai_is_not_caught() -> None:
    assert check_no_latin("연기는 여기서 멈출게. 나는 사람이 아니라 AI야.") is None
    assert latin_words("나는 AI야. Wait, keep it short.") == ["Wait", "keep", "it", "short"]  # AI만 빼고 나머지는 그대로 잡는다
