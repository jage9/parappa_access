# Cut-scene narration review

This is a readable review copy of the current authored entries in
`scripts/cutscene_tracks.py`. It contains 48 runtime cues for the opening,
title animation, stage introductions/outros, and ending.

## How to read this review

- Each stable ID is `movie_key:start_frame`. Use that ID when marking a cue
  `KEEP`, `CUT`, or `REWORD`.
- Times are local to the movie and reset to `00:00.0` for every movie. They
  use the verified 15-frame-per-second movie clock and show the inclusive
  start to exclusive end of the speech window.
- An entry is a speech window, not a guaranteed speech duration. A cue can be
  omitted when the movie is entered late, skipped, paused, stalled, or has
  spoken subtitle audio in the window.
- `held-subtitle permission` marks a reviewed quiet gap where the preceding
  subtitle may remain onscreen after its voice ends. A new subtitle still
  cancels narration; this is not permission to speak over dialogue.
- The up-to-220-words-per-minute authoring budget is a planning limit only; it
  does not set the user's NVDA or other screen-reader speech rate.
- Editing this Markdown review alone does not change runtime narration. Apply
  accepted changes to `scripts/cutscene_tracks.py` after review.

## Opening

- `opening:465` | `00:31.0-00:35.3` | `The End. PaRappa and friends leave the cinema.`
- `opening:707` | `00:47.1-00:48.7` | `Chunky Burger.`
- `opening:823` | `00:54.9-00:55.6` | `Tray arrives.` *(held-subtitle permission)*
- `opening:918` | `01:01.2-01:02.4` | `Another tray arrives.` *(held-subtitle permission)*
- `opening:1202` | `01:20.1-01:22.9` | `A tray slides over with just one glass.`

## Title animation

- `title_animation:5` | `00:00.3-00:02.3` | `Title animation.`

## Stage 1 intro

- `stage1_intro:75` | `00:05.0-00:07.0` | `Two punks enter.`
- `stage1_intro:555` | `00:37.0-00:39.4` | `Joe Chin swoops in wearing a blue cape.`
- `stage1_intro:1095` | `01:13.0-01:16.0` | `PaRappa imagines flattening both punks.`
- `stage1_intro:1305` | `01:27.0-01:29.0` | `An onion-trimmed dojo.`
- `stage1_intro:1347` | `01:29.8-01:31.3` | `An onion-headed master meditates.`

## Stage 2 intro

- `stage2_intro:83` | `00:05.5-00:08.3` | `Outside Phat Donut, PaRappa meets Sunny, Katy and P.J.`
- `stage2_intro:1335` | `01:29.0-01:32.0` | `Joe's red limousine crashes into Phat Donut, trailing smoke.`
- `stage2_intro:1560` | `01:44.0-01:49.0` | `The limousine becomes a rocket and flies away.`
- `stage2_intro:1965` | `02:11.0-02:13.3` | `U-Drive-U driving school, with moose instructor Mooselini.`

## Stage 3 intro

- `stage3_intro:510` | `00:34.0-00:37.0` | `Sunny sits beside PaRappa in the convertible.`
- `stage3_intro:1050` | `01:10.0-01:12.5` | `PaRappa imagines a candlelit dinner with Sunny.`
- `stage3_intro:1493` | `01:39.5-01:41.3` | `The car hurtles past planets.`
- `stage3_intro:1575` | `01:45.0-01:46.8` | `The car lands, scattered in pieces.`
- `stage3_intro:2365` | `02:37.7-02:40.7` | `Master Prince Fleaswallow. Great Big Sale. A frog's stall.` *(held-subtitle permission)*

## Stage 4 intro

- `stage4_intro:855` | `00:57.0-01:01.0` | `PaRappa enters the Fresh Bake Shop.`
- `stage4_intro:975` | `01:05.0-01:09.0` | `Total Love: a tall pink cake with hearts.`
- `stage4_intro:1050` | `01:10.0-01:14.0` | `Daisy: a small brown cake covered in daisies.`
- `stage4_intro:1130` | `01:15.3-01:20.3` | `PaRappa imagines presenting Sunny with the daisy cake.`
- `stage4_intro:1425` | `01:35.0-01:37.1` | `A cake above the clouds.` *(held-subtitle permission)*
- `stage4_intro:2010` | `02:14.0-02:20.7` | `Joe pats PaRappa's back. The cake flips into PaRappa's face.`

## Stage 5 intro

- `stage5_intro:60` | `00:04.0-00:09.5` | `Happy Birthday Sunny. Friends gather around a cake at a woodland picnic.`
- `stage5_intro:255` | `00:17.0-00:20.3` | `PaRappa digs into the cake.`
- `stage5_intro:540` | `00:36.0-00:40.0` | `Katy and P.J. leave PaRappa alone with Sunny among the trees.`
- `stage5_intro:645` | `00:43.0-00:48.0` | `At sunset, PaRappa and Sunny walk together.`
- `stage5_intro:810` | `00:54.0-00:57.3` | `An animated diagram shows PaRappa's stomach and winding intestines.`
- `stage5_intro:1080` | `01:12.0-01:17.3` | `In PaRappa's imagination, flying toilets replace the birds.`
- `stage5_intro:1208` | `01:20.5-01:24.3` | `PaRappa stiffens, hands pressed against his stomach.`
- `stage5_intro:2115` | `02:21.0-02:23.0` | `Hot Gas station.`
- `stage5_intro:2175` | `02:25.0-02:28.0` | `Hot Restroom. In rear.`
- `stage5_intro:2505` | `02:47.0-02:49.3` | `His four teachers queue outside the restroom.` *(held-subtitle permission)*

## Stage 6 intro

- `stage6_intro:135` | `00:09.0-00:12.3` | `A yellow invitation from Rodney.`
- `stage6_intro:210` | `00:14.0-00:17.3` | `PaRappa pictures Sunny's smiling, flower-framed face.`
- `stage6_intro:285` | `00:19.0-00:21.9` | `PaRappa calls Sunny on his blue telephone.`
- `stage6_intro:2068` | `02:17.9-02:19.7` | `PaRappa joins Mushi onstage.`

## Stage 1 outro

- `stage1_outro:210` | `00:14.0-00:15.4` | `Both punks collapse.` *(held-subtitle permission)*

## Stage 2 outro

- `stage2_outro:45` | `00:03.0-00:04.9` | `Rodney State driver's license. PaRappa.`

## Stage 3 outro

- `stage3_outro:45` | `00:03.0-00:08.0` | `PaRappa and his dad sit in a silver convertible.`

## Stage 4 outro

- `stage4_outro:75` | `00:05.0-00:09.5` | `Happy Birthday Sunny, in icing between two shrimp.`
- `stage4_outro:188` | `00:12.5-00:16.5` | `PaRappa lies back, smiling.`

## Ending

- `ending:303` | `00:20.2-00:24.0` | `On the cinema screen, a white car drives away through town.`
- `ending:383` | `00:25.5-00:28.0` | `The End.`
- `ending:555` | `00:37.0-00:39.7` | `End credits scroll.`
