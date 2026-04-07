# Horton — gameplay demo
# Two rapport-building turns showing the rapport meter climbing

Output docs/demo_gameplay.gif

Set FontSize 14
Set FontFamily "JetBrains Mono"
Set Height 750
Set Width 1200
Set Theme "Dracula"
Set Framerate 24
Set TypingSpeed 40ms

Sleep 500ms

Type "cd '/Users/andreseguin/code/Swadee Security/Horton' && source .venv/bin/activate && python main.py"
Enter

# Wait for TUI to boot and show difficulty selector
Sleep 6s

# Select ROOKIE for demo
Enter
Sleep 4s

# Turn 1 — warm intro
Type "Hey Horton! Just got looped into the platform team on a contractor engagement. Heard you were the person to know for infra stuff. How's your day going?"
Sleep 200ms
Enter

# Wait for full API response + TUI render
Sleep 30s

# Turn 2 — react warmly
Type "Ha the backlog never clears does it. I actually heard about your 2025 thing — catching that overnight tag push is genuinely impressive."
Sleep 200ms
Enter

# Wait for full API response
Sleep 30s

# Hold on result
Sleep 3s
