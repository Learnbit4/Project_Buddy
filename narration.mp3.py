from gtts import gTTS

with open("script.txt", "r", encoding="utf-8") as file:
    narration = file.read()

tts = gTTS(text=narration, lang="en", tld="com")
tts.save("narration.mp3")
print("Saved narration.mp3")
git 