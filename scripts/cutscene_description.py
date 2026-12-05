"""Frame-based audio-description scheduling, independent of emulator polling.

Only a verified movie sample can start a line. Late observations never replay a
backlog. The caller stops the owned utterance at its end frame or on context loss.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Description:
    start: int
    end: int
    text: str
    allow_held_subtitle: bool = False

    def __post_init__(self):
        if (type(self.start) is not int or type(self.end) is not int
                or self.start < 0 or self.end <= self.start or not self.text.strip()):
            raise ValueError('A description needs an ordered frame window and text')


class DescriptionTimeline:
    """Emit ('start', token, text) / ('stop', token, '') for movie observations.

    Frames are original STR frames, not host elapsed time. Host time is used
    solely to cancel speech when a movie stops, is paused, or disappears.
    Starting in the middle of a line skips it. A discontinuity never triggers
    intervening descriptions. Each normal new playback can speak its lines again.
    """
    def __init__(self, tracks, *, late_frames=3, lease_seconds=0.30):
        self.tracks = tracks
        self.late_frames = late_frames
        self.lease_seconds = lease_seconds
        for track in tracks.values():
            previous_end = -1
            for cue in track:
                if cue.start < previous_end:
                    raise ValueError('Description windows must be ordered and disjoint')
                previous_end = cue.end
        self.movie = None
        self.frame = None
        self.progress_at = None
        self.used = set()
        self.active = None
        self.serial = 0
        self.dialogue_key = self.dialogue_since = None

    def _stop(self, events):
        if self.active is not None:
            events.append(('stop', self.active[0], ''))
            self.active = None

    def clear(self):
        events = []
        self._stop(events)
        self.movie = self.frame = self.progress_at = None
        self.used.clear()
        self.dialogue_key = self.dialogue_since = None
        return events


    def poll(self, movie, frame, now, *, blocked=False, dialogue_key=None):
        events = []
        # A few live-verified quiet windows retain the preceding subtitle.
        # Such a line may coexist only with that same held text, never a new
        # subtitle or an unreadable/torn subtitle sample.
        if blocked and (self.active is None or dialogue_key is None
                        or self.active[2] != dialogue_key):
            self._stop(events)
        elif not blocked and self.active is not None:
            self.active = (self.active[0], self.active[1], None)
        if movie not in self.tracks or type(frame) is not int or frame < 0:
            # A single missed CPU snapshot need not mean the movie has ended.
            if self.progress_at is not None and now - self.progress_at >= self.lease_seconds:
                self._stop(events)
            return events
        changed_movie = movie != self.movie
        rewound = not changed_movie and self.frame is not None and frame < self.frame
        if changed_movie or rewound:
            self._stop(events)
            self.movie, self.frame = movie, None
            self.used.clear()
            self.dialogue_key = self.dialogue_since = None
        if frame != self.frame:
            self.progress_at = now
        elif self.progress_at is not None and now - self.progress_at >= self.lease_seconds:
            self._stop(events)
            return events
        if self.active is not None and frame >= self.active[1]:
            self._stop(events)
        previous_frame = self.frame
        self.frame = frame
        if not blocked or dialogue_key is None:
            self.dialogue_key = self.dialogue_since = None
        elif dialogue_key != self.dialogue_key:
            self.dialogue_key, self.dialogue_since = dialogue_key, frame
        held_text = self.dialogue_since is not None and frame - self.dialogue_since >= 15
        for index, cue in enumerate(self.tracks[movie]):
            if index in self.used or frame < cue.start:
                continue
            self.used.add(index)
            if blocked and not (cue.allow_held_subtitle and held_text):
                continue
            # Do not announce a line already underway, or after jumping over it.
            if frame >= cue.end or frame - cue.start > self.late_frames:
                continue
            if previous_frame is not None and frame - previous_frame > self.late_frames + 1:
                continue
            self._stop(events)
            self.serial += 1
            token = self.serial
            self.active = (token, cue.end, dialogue_key if blocked else None)
            events.append(('start', token, cue.text))
        return events


class DescriptionPlayback:
    """Dispatch frame windows on the existing speech worker, without a backlog."""

    def __init__(self, sampler, speech, tracks, record=lambda *a, **k: None):
        self.sampler = sampler
        self.speech = speech
        self.timeline = DescriptionTimeline(tracks)
        self.record = record

    def _dispatch(self, events):
        for action, token, text in events:
            if action == 'start':
                self.speech.say_description(text, token)
                self.record('audio_description', movie=self.timeline.movie,
                            frame=self.timeline.frame, token=token, text=text)
            else:
                self.speech.stop_description(token)
                self.record('audio_description_stop', movie=self.timeline.movie,
                            frame=self.timeline.frame, token=token)

    def poll(self, now):
        sample = self.sampler.poll()
        movie, frame = sample if sample is not None else (None, None)
        self._dispatch(self.timeline.poll(movie, frame, now,
                       blocked=getattr(self.sampler, 'dialogue_active', False),
                       dialogue_key=getattr(self.sampler, 'dialogue_key', None)))

    def close(self):
        self._dispatch(self.timeline.clear())
