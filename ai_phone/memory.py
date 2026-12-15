"""Rolling multi-turn conversation memory.

The LLM itself is stateless, so follow-up questions ("what about tomorrow?")
need the previous turns replayed. This keeps a tiny sliding window of turns
bounded by both turn count and total word count so prompts stay cheap and short.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Turn:
    user: str
    assistant: str


class Conversation:
    """A bounded rolling window of user/assistant turns."""

    def __init__(self, max_turns: int = 4, max_words: int = 120) -> None:
        self.max_turns = max(0, int(max_turns))
        self.max_words = max(0, int(max_words))
        self._turns: deque[Turn] = deque()

    # ------------------------------------------------------------ mutators
    def add(self, user: str, assistant: str) -> None:
        if self.max_turns <= 0:
            return
        user = (user or "").strip()
        assistant = (assistant or "").strip()
        if not user or not assistant:
            return

        self._turns.append(Turn(user, assistant))
        while len(self._turns) > self.max_turns:
            self._turns.popleft()
        self._trim_words()

    def clear(self) -> None:
        self._turns.clear()

    def reconfigure(self, max_turns: int, max_words: int) -> None:
        """Apply new limits after the user changes settings mid-session."""
        self.max_turns = max(0, int(max_turns))
        self.max_words = max(0, int(max_words))
        if self.max_turns <= 0:
            self._turns.clear()
            return
        while len(self._turns) > self.max_turns:
            self._turns.popleft()
        self._trim_words()

    # ------------------------------------------------------------- queries
    def messages(self, next_user: str | None = None) -> list[dict[str, str]]:
        """Return chat messages in OpenAI format, optionally ending with ``next_user``."""
        messages: list[dict[str, str]] = []
        for turn in self._turns:
            messages.append({"role": "user", "content": turn.user})
            messages.append({"role": "assistant", "content": turn.assistant})
        if next_user is not None:
            messages.append({"role": "user", "content": next_user})
        return messages

    def snapshot(self) -> list[dict[str, str]]:
        """Flattened ``role``/``content`` list for UIs and APIs."""
        return [
            {"role": role, "content": turn.user if role == "user" else turn.assistant}
            for turn in self._turns
            for role in ("user", "assistant")
        ]

    @property
    def turns(self) -> tuple[Turn, ...]:
        return tuple(self._turns)

    @property
    def word_count(self) -> int:
        return sum(len(turn.user.split()) + len(turn.assistant.split()) for turn in self._turns)

    def __len__(self) -> int:
        return len(self._turns)

    def _trim_words(self) -> None:
        if self.max_words <= 0:
            return
        # Always keep the newest turn; drop the oldest until the budget fits.
        while len(self._turns) > 1 and self.word_count > self.max_words:
            self._turns.popleft()
