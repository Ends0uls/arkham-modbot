# Used on both questions and page titles when scoring auto replies.
# Plurals and -ing/-ed are handled already, just add the base word.

# every word in a row counts as the same word
SYNONYMS = [
    ("skin", "suit", "costume", "outfit"),
    ("mesh", "model"),
    ("texture", "tex"),
    ("anim", "animation", "animate"),
    ("audio", "sound", "music", "voice", "sfx"),
    ("shading", "shader", "material"),
    ("colour", "color"),
    ("aniso", "anisotropy", "anisotropic"),
    ("emissive", "glow"),
    ("char", "character"),
]

# word in the question -> pages about this get BOOST on top of their score
BOOSTS = {
    "slot": "skin",
}
BOOST = 0.25
