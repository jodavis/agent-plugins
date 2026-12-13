import sys
from pathlib import Path

# Tests import the team chat format (context_chat.py) directly; it lives in use-team-chat.
_TEAM_CHAT_SCRIPTS = Path(__file__).resolve().parents[2] / "use-team-chat" / "scripts"
if str(_TEAM_CHAT_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_TEAM_CHAT_SCRIPTS))
