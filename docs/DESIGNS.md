# Stickman channel: 3 locked designs

Use only these 3 designs for every clip. Pick one per clip and rotate between them.
Language for all on-screen text: English. Format: 9:16 vertical 1080x1920, 30 fps.
Backgrounds: rich, detailed scenes (props, textures, windows with city/sky, light pools, contact shadows), never flat or empty.
Backgrounds must CHANGE WITH THE STORY: build a new set for each location or story beat (e.g. bedroom -> street -> office -> mountain top), and let time, weather and lighting shift with the plot. Do not reuse one fixed backdrop for the whole clip. The design (figure look, palette treatment, typography, effects) stays locked while the scenes change.

## 1. SPOTLIGHT (from "stickman_one_plank_a_day")
Reference: reference/SPOTLIGHT.png, ../stickman_one_plank_a_day.mp4
- Figures: off-white (#EEECE8) round-headed stickmen, thick rounded limbs, dark outline, two oval black eyes.
- Set: dark, warm-tinted stage. Volumetric spotlight cones from above: RED over the "wrong choice" character, GOLD over the "right choice" character. Gold sun rays at the payoff. Floating dust in the light.
- Text: Poppins Bold, white with dark stroke, two-line captions at the top; key phrase in gold (#FAC86E). Small dark label chips with coloured outline over characters.
- Sound: soft pad chords, wooden/foley hits on actions, three-note chime on the final message.

## 2. NIGHT (skill style B10, Slice of Life, cool night palette)
Reference: reference/B10.png, ../styles/sample_B10.mp4
- Figures: solid white, FACELESS (no eyes), no outline, soft cyan glow around the body.
- Set: deep navy/blue night, city skyline with lit windows, stars, moon, bokeh; interiors in cool tints. Warm lamp or screen light as local accents only.
- Text: Poppins Bold, up to two lines at the top, white with gold (#FFD678) keyword. Big state cards (DAY 71, SCREEN TIME) when time or quantity drives the story.
- Sound: no narration by default; music + foley + low room tone.

## 3. RETRO (skill style B3, Retro TV)
Reference: reference/B3.png, ../styles/sample_B3.mp4
- Figures: glowing white stickmen with simple black eyes, bloom.
- Set: black screen, every object drawn in thin grey (#969696) outlines, dark-red danger shapes, CRT bezel, scanlines, slight RGB split, grain, "REC ●" + timecode + channel tag.
- Text: Space Mono Bold, ALL CAPS, ONE line, centred in the middle band (or bottom); key line in red (#FF6060). Small grey caps labels under objects.
- Sound: triangle-wave pad, tape hiss, crisp foley.

## Shared rules
- Story = a visual metaphor or a cause-and-effect choice; start with action in the first second; one clear payoff + closing line.
- Characters keep the same skeleton and proportions across designs; only the rendering changes.
- Engine: engine/three_designs_engine.py (python3 three_designs_engine.py SPOT|NIGHT|RETRO out.mp4); fonts in fonts/ (copy to /tmp/fonts/ before running).
