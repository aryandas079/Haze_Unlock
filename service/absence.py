"""Walk-away lock timing, shared by the standalone presence watcher and the face service's own watcher."""


class AbsenceTracker:
    """Decides when the walk-away lock is due.

    The count starts at the first check that finds neither a face nor keyboard or mouse use, and the
    lock is due once it reaches the set time. Keyboard or mouse use always restarts it. A face
    restarts it only when it is seen in two of the last three checks. A lone detection is often a
    false hit (a dim, empty room, a picture or a screen in view), and letting one restart the whole
    count kept the lock from ever firing. A missed lock leaves the PC open; an extra lock costs a
    glance at the camera, since Haze unlocks by face.
    """

    WINDOW = 3  # checks remembered
    NEEDED = 2  # of them with a face, to count as someone in front of the screen

    def __init__(self):
        self.started = None  # when the current absence count began (monotonic seconds), or None
        self.recent = []     # whether each of the latest checks saw a face, oldest first

    @property
    def counting(self):
        return self.started is not None

    def stop(self):
        """Stop counting without a check, for example while locked or while the camera is someone else's."""
        self.started = None
        self.recent = []

    def check(self, now, face, active, timeout):
        """Record one check and return (state, elapsed seconds).

        state is "active" (keyboard or mouse use), "present" (a face, confirmed while counting),
        "lone_face" (a single face while counting: the count goes on), "absent" (counting) or
        "lock" (the set time is reached; counting starts over).
        """
        self.recent = (self.recent + [bool(face)])[-self.WINDOW:]
        if active:
            self.started = None
            return "active", 0.0
        if face and (self.started is None or sum(self.recent) >= self.NEEDED):
            self.started = None
            return "present", 0.0
        if self.started is None:
            self.started = now
        elapsed = now - self.started
        if timeout is not None and elapsed >= float(timeout):
            self.stop()
            return "lock", elapsed
        return ("lone_face" if face else "absent"), elapsed
