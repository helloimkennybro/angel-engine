"""The engine: plays a character, holds none.

    engine/app/        the window, the UI, music, the OS layer (main.py is the entry point)
    engine/rig/        the version-dispatched Spine runtime and the chest jiggle
    engine/behavior/   the animation controller, expression, eyes, lip-sync, touch
    engine/voice/      the voice service (Irodori-TTS), run in its own process
    engine/models/     the voice models, shared by every character
    engine/pack.py     loads a character folder: characters/<id>/character.json and everything it points to

Run:  python3 run.py [--character yuuka] [--no-voice]
"""
