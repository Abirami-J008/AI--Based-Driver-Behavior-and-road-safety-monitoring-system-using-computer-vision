import pyttsx3

# Set this to a number from the list below if you want to pick a voice yourself
VOICE_INDEX = None

FEMALE_NAMES = ["zira", "heera", "hazel", "susan", "eva", "linda", "catherine"]

engine = pyttsx3.init()      # uses the Windows speech system
voices = engine.getProperty("voices")

print("Voices installed on this laptop:")
for i, v in enumerate(voices):
    print(f"  {i} | {v.name} | gender: {getattr(v, 'gender', 'unknown')}")


def pick_female_voice(voice_list):
    # 1) a voice that reports itself as female
    for v in voice_list:
        if str(getattr(v, "gender", "")).lower().startswith("f"):
            return v
    # 2) a voice with a well-known female name
    for hint in FEMALE_NAMES:
        for v in voice_list:
            if hint in v.name.lower():
                return v
    return None


if VOICE_INDEX is not None:
    chosen = voices[VOICE_INDEX]
else:
    chosen = pick_female_voice(voices)

if chosen is None:
    print("\nNo female voice found on this laptop.")
else:
    print(f"\nUsing voice: {chosen.name}")
    engine.setProperty("voice", chosen.id)
    engine.setProperty("rate", 165)      # speaking speed (default is about 200)
    engine.setProperty("volume", 1.0)    # 0.0 to 1.0
    engine.say("Drowsiness detected. Your eyes have been closed too long. Please stay alert.")
    engine.runAndWait()
    print("Done.")