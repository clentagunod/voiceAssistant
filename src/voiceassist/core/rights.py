"""What a saved voice may do. Less than everything is meant for a student who helps in class.

This is as safe as Voice Recognition itself: good against mistakes, but not a lock.
"""

EVERYTHING, CAREFUL, SLIDES = "everything", "careful", "slides"
RIGHTS = {  # and what the window calls them
    EVERYTHING: "Everything",
    CAREFUL: "Everything except passwords, typing and power",
    SLIDES: "Only slides, timer and score",
}
_REFUSALS = {
    CAREFUL: "{} may not do that. It takes a voice that may do everything.",
    SLIDES: "{} may only control the slides, the timer and the score.",
}
_SLIDES = ("presentation.", "timer.", "clock.")
_ON_THE_COMPUTER = ("timer ", "score ", "slides find ")
_ALWAYS = {"mode stop", "remind stop"}  # Whoever may do anything at all may also stop it.


def refusal(name: str, rights: str, action: str, target: str, needs_trust: bool) -> str:
    """Why this voice may not do this, or "" if it may. `needs_trust` marks private things."""
    if rights == EVERYTHING:
        return ""
    if rights == CAREFUL:
        is_allowed = not needs_trust
    elif action == "computer.run":
        is_allowed = target.startswith(_ON_THE_COMPUTER) or target in _ALWAYS
    else:
        is_allowed = action.startswith(_SLIDES)
    return "" if is_allowed else _REFUSALS.get(rights, _REFUSALS[SLIDES]).format(name)
