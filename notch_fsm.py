"""When the island is hidden, small or open - the rules, with no Tk in here so they can be tested.

Idea borrowed from heynixi's notch (itself after Coucou's island, MIT, Louis Raill):
  hidden - only a thin line at the top of the screen; nothing else in your way
  small  - the pill with Tin's status (busy, a timer running, waiting for your OK...)
  open   - the panel with the few buttons

Rules:
  - Resting the pointer on the island opens it after HOVER_OPEN_S; just passing over only peeks.
  - Opened by hovering, it folds FOLD_S after the pointer leaves.
  - While Tin is busy, or something is pinned (a question waiting for your OK, a timer,
    recording, hands-off), it never goes below small.
  - Idle and untouched, it fades to the thin line after IDLE_HIDE_S.
"""

HIDDEN, SMALL, OPEN = "hidden", "small", "open"


class NotchFSM:
    HOVER_OPEN_S = 0.35
    FOLD_S = 0.6
    IDLE_HIDE_S = 2.5

    def __init__(self, now=0.0):
        self.state = SMALL  # show the pill briefly at start, then fade to the line
        self._enter = None
        self._left = None
        self._idle_since = now

    def _rest(self, now, active):
        if active:
            self._idle_since = None
            return SMALL
        if self._idle_since is None:
            self._idle_since = now
        return SMALL if now - self._idle_since < self.IDLE_HIDE_S else HIDDEN

    def update(self, now, inside, active):
        """inside: the pointer is over the island. active: busy or pinned. Returns the new state."""
        rest = self._rest(now, active)
        if inside:
            self._left = None
            if self._enter is None:
                self._enter = now
            if self.state != OPEN:
                self.state = OPEN if now - self._enter >= self.HOVER_OPEN_S else SMALL
            self._idle_since = now if not active else None  # touching it counts as activity
        else:
            self._enter = None
            if self.state == OPEN:
                if self._left is None:
                    self._left = now
                if now - self._left >= self.FOLD_S:
                    self.state, self._left = rest, None
            else:
                self.state = rest
        return self.state
