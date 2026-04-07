# Horton — intro / difficulty selection demo

Output docs/demo_intro.gif

Set FontSize 15
Set FontFamily "JetBrains Mono"
Set Height 700
Set Width 1200
Set Theme "Dracula"
Set Framerate 24
Set TypingSpeed 60ms

Sleep 500ms

Type "cd '/Users/andreseguin/code/Swadee Security/Horton' && source .venv/bin/activate && python main.py"
Enter

# Wait for TUI to boot and show the difficulty selector
Sleep 6s

# Hold on the title/difficulty screen
Sleep 3s

# Select OPERATOR (second option)
Down
Sleep 500ms
Enter

# Show a turn of the game starting
Sleep 4s
