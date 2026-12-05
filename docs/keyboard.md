# DuckStation keyboard layout

In the launcher, menus show one item per line. Up/Down selects, Enter opens,
and number shortcuts still work. In Settings, Left/Right changes the selected
setting. Enter opens the audio-device or cue-volume menus; on/off settings can
also be toggled with Enter. Volume changes preview the current X sound. These
launcher keys do not change game controls.

Audio description is Settings item 6 and is on by default. It provides sparse
descriptions of selected non-dialogue visual story scenes in the opening, the
six stage introductions, and the ending. It does not repeat dialogue or songs
and does not prompt during a response. Coverage and timing are still being
validated, so title cards, loading or transition screens, and other visuals
may not all be described. A screen reader's speech rate affects how long a
description takes; a cue that becomes late is omitted, and skipping a scene
stops pending description speech.

The accessible launcher now uses the stock keyboard-to-controller mapping
from the installed DuckStation build, 0.1-11893-g3b30876e9:
[GetKeyboardGenericBindingMapping](https://raw.githubusercontent.com/stenzek/duckstation/3b30876e9/src/util/input_manager.cpp).

| Key | Controller action |
| --- | --- |
| I | Triangle |
| J | Square |
| K | X / confirm |
| L | Circle / cancel where the game supports it |
| Q / E | L1 / R1 |
| 1 / 3 | L2 / R2 |
| Arrow keys | D-pad |
| Enter | Start / pause / skip scenes |
| Backspace | Select |

Accessibility helpers use Z for score, X for the current rating, and ? for
hints. Slash also reads hints without holding Shift. The emulator must have
focus. Helpers do not send controller buttons. The current digital-controller
setup has no analogue sticks; W/A/S/D and T/F/G/H are not reassigned as helpers.
The rating starts at Good once the gameplay HUD is active. Keyboard X can
read it then; initial Good is not automatically announced. Later rating
changes are announced automatically. Reaching Cool announces "Cool. Freestyle,
note cues off." and mutes the teacher-button cues, since Cool lets you rap
freely without following the chart. Dropping back to Good announces "Good.
Note cues on." and the cues resume.

Learn sounds lists I/J/K/L/Q/E in that order, then Handoff. Arrows announce
the selected item without playing it. Enter or a letter plays the sound
without repeating its name. Handoff can be played with Enter.
With panning enabled, J/Square is 80% left and I/Triangle is 35% left,
matching their keyboard positions. Q/L1 remains 60% left; K/X, E/R1
and L/Circle remain 35%, 60% and 80% right respectively.
The handoff chirp is automatic when enabled; it has no dedicated play key.
Learn bindings and its instructions are derived from the same mapping the launcher
applies to DuckStation. Shoulder names print as "L 1" and "R 1" for pronunciation.
Native in-game hints use controller button names, such as "X Confirm" and
"Circle Cancel"; X here means the button on K, not the rating helper key.
A recognized SDL controller
continues to work alongside the keyboard.
