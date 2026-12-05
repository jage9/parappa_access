"""Original concise descriptions for the pinned US disc's 15 fps movies.

Windows are deliberately shorter than the available dialogue gaps. See
docs/audio-description-research.md and docs/findings.md for evidence/limitations.
Existing stage-card speech remains separate; never describe response notes.
"""
from cutscene_description import Description


TRACKS = {
    'opening': (
        Description(465, 529, 'The End. PaRappa and friends leave the cinema.'),
        Description(707, 731, 'Chunky Burger.'),
        # Recorded voice gaps; the preceding order's subtitle briefly persists.
        Description(823, 834, 'Tray arrives.', allow_held_subtitle=True),
        Description(918, 936, 'Another tray arrives.', allow_held_subtitle=True),
        Description(1202, 1244, 'A tray slides over with just one glass.'),
    ),
    'title_animation': (Description(5, 34, 'Title animation.'),),
    'stage1_intro': (
        Description(75, 105, 'Two punks enter.'),
        Description(555, 591, 'Joe Chin swoops in wearing a blue cape.'),
        Description(1095, 1140, 'PaRappa imagines flattening both punks.'),
        Description(1305, 1335, 'An onion-trimmed dojo.'),
        Description(1347, 1370, 'An onion-headed master meditates.'),
    ),
    'stage2_intro': (
        Description(83, 125, 'Outside Phat Donut, PaRappa meets Sunny, Katy and P.J.'),
        Description(1335, 1380, "Joe's red limousine crashes into Phat Donut, trailing smoke."),
        Description(1560, 1635, 'The limousine becomes a rocket and flies away.'),
        Description(1965, 2000, 'U-Drive-U driving school, with moose instructor Mooselini.'),
    ),
    'stage3_intro': (
        Description(510, 555, 'Sunny sits beside PaRappa in the convertible.'),
        Description(1050, 1087, 'PaRappa imagines a candlelit dinner with Sunny.'),
        Description(1493, 1520, 'The car hurtles past planets.'),
        Description(1575, 1602, 'The car lands, scattered in pieces.'),
        Description(2365, 2410, "Master Prince Fleaswallow. Great Big Sale. A frog's stall.", allow_held_subtitle=True),
    ),
    'stage4_intro': (
        Description(855, 915, 'PaRappa enters the Fresh Bake Shop.'),
        Description(975, 1035, 'Total Love: a tall pink cake with hearts.'),
        Description(1050, 1110, 'Daisy: a small brown cake covered in daisies.'),
        Description(1130, 1205, 'PaRappa imagines presenting Sunny with the daisy cake.'),
        # "Look" finishes ~94.24 s; its unchanged subtitle lasts until 95.87.
        Description(1425, 1457, 'A cake above the clouds.', allow_held_subtitle=True),
        Description(2010, 2110, "Joe pats PaRappa's back. The cake flips into PaRappa's face."),
    ),
    'stage5_intro': (
        Description(60, 142, 'Happy Birthday Sunny. Friends gather around a cake at a woodland picnic.'),
        Description(255, 305, 'PaRappa digs into the cake.'),
        Description(540, 600, 'Katy and P.J. leave PaRappa alone with Sunny among the trees.'),
        Description(645, 720, 'At sunset, PaRappa and Sunny walk together.'),
        Description(810, 860, "An animated diagram shows PaRappa's stomach and winding intestines."),
        Description(1080, 1160, "In PaRappa's imagination, flying toilets replace the birds."),
        Description(1208, 1265, 'PaRappa stiffens, hands pressed against his stomach.'),
        Description(2115, 2145, 'Hot Gas station.'),
        Description(2175, 2220, 'Hot Restroom. In rear.'),
        # Live mixed audio ends "Hurry up" at movie ~166.1 s, but its subtitle
        # remains until the film ends. Permit only that already-held text.
        Description(2505, 2540, 'His four teachers queue outside the restroom.', allow_held_subtitle=True),
    ),
    'stage6_intro': (
        Description(135, 184, 'A yellow invitation from Rodney.'),
        Description(210, 260, "PaRappa pictures Sunny's smiling, flower-framed face."),
        Description(285, 328, 'PaRappa calls Sunny on his blue telephone.'),
        # The intervening song has vocals even in some subtitle-free frames.
        Description(2068, 2095, 'PaRappa joins Mushi onstage.'),
    ),
    # Joe's rapid speech ends ~13.1 s; its last subtitle remains until 15.53.
    'stage1_outro': (Description(210, 231, 'Both punks collapse.', allow_held_subtitle=True),),
    'stage2_outro': (Description(45, 74, "Rodney State driver's license. PaRappa."),),
    'stage3_outro': (
        Description(45, 120, 'PaRappa and his dad sit in a silver convertible.'),
    ),
    'stage4_outro': (
        Description(75, 142, 'Happy Birthday Sunny, in icing between two shrimp.'),
        Description(188, 247, 'PaRappa lies back, smiling.'),
    ),
    'ending': (
        Description(303, 360, 'On the cinema screen, a white car drives away through town.'),
        Description(383, 420, 'The End.'),
        Description(555, 595, 'End credits scroll.'),
        # The post-credits teaser runs under vocals; its text is in STORY.md.
    ),
}
